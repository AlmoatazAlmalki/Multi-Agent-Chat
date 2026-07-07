"""GitHub integration. Every project pushes with its OWNER's connected GitHub account (per-user
OAuth) — there is deliberately NO operator/shared token fallback. Status uses the schema enum
exactly: `committed` = recorded (owner not connected / no repo), `pushed` = push succeeded,
`failed` = push errored.
"""
from __future__ import annotations

import base64
import logging

import httpx

from ..config import settings
from ..crypto import decrypt
from ..events import COMMIT_CREATED, MESSAGE_CREATED, envelope
from ..models import AuditLog, Commit, Conversation, Message, Project, User
from ..redis_client import channel_project, channel_thread, publish

log = logging.getLogger("integrations.github")


async def create_user_repo(token: str, name: str, private: bool, description: str = "") -> tuple[str, str]:
    """Create a repo under the authenticated user's account. Returns (full_name, html_url).

    Raises httpx.HTTPStatusError; 422 typically means the name already exists (caller retries with a
    suffix). `auto_init=True` gives the repo a default branch so later contents PUTs succeed.
    """
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(
            "https://api.github.com/user/repos",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            json={"name": name, "private": private, "description": description or "Created by Multi-Agent Platform",
                  "auto_init": True},
        )
        r.raise_for_status()
        data = r.json()
    return data["full_name"], data["html_url"]


async def _owner_token(session, project: Project | None) -> str | None:
    """The project owner's decrypted GitHub token, or None if the owner hasn't connected GitHub."""
    if project is None:
        return None
    owner = await session.get(User, project.owner_id)
    if owner is None or not owner.github_token_enc:
        return None
    try:
        return decrypt(owner.github_token_enc)
    except Exception:  # noqa: BLE001 — corrupt/rotated key: treat as not connected rather than crash
        log.warning("failed to decrypt github token for user %s", project.owner_id)
        return None


async def record_commit(session, redis, conv: Conversation, qa_message: Message) -> Commit:
    """Called only on a QA APPROVE. Pushes with the project OWNER's token to the project's own repo.
    No shared/operator credentials are ever used."""
    project = await session.get(Project, conv.project_id)
    repo = project.github_repo if project else None      # per-project repo ONLY — no default fallback
    token = await _owner_token(session, project)         # owner's token ONLY — no operator fallback

    sha: str | None = None
    url: str | None = None
    status = "committed"  # recorded; no external push
    error: str | None = None

    if token and repo:
        try:
            sha, url = await _push_summary(repo, token, conv, qa_message)
            status = "pushed"
        except Exception as exc:  # noqa: BLE001
            status = "failed"
            error = str(exc)
            log.exception("github push failed")

    commit = Commit(
        project_id=conv.project_id, message_id=qa_message.id,
        repo=repo or "(no repo — owner not connected)", branch=settings.github_branch,
        commit_message=f"QA approved conversation {conv.id}",
        sha=sha, url=url, status=status, author="qa",
    )
    session.add(commit)
    session.add(AuditLog(project_id=conv.project_id, actor="qa", action="commit.push",
                         entity_type="commit", payload={"status": status, "repo": repo, "error": error}))
    await session.flush()  # assigns commit.id

    if url:
        summary = f"✅ Pushed to {repo} — {status}\n{url}"
    elif not token:
        summary = "📝 Commit recorded — connect your GitHub account to push it to your own repo."
    elif not repo:
        summary = "📝 Commit recorded — this project has no repo yet."
    else:
        summary = f"⚠️ Push to {repo} failed — {error or 'unknown error'}. Recorded only."
    note = Message(project_id=conv.project_id, thread_id=conv.origin_thread, conversation_id=conv.id,
                   sender="system", receiver="user", type="system_message", content=summary)
    session.add(note)
    await session.flush()

    pid = str(conv.project_id)
    from ..serializers import message_payload  # local import avoids a cycle at module load
    await publish(redis, channel_thread(str(conv.origin_thread)),
                  envelope(MESSAGE_CREATED, message_payload(note), str(conv.origin_thread)))
    await publish(redis, channel_project(pid), envelope(COMMIT_CREATED, {
        "project_id": pid, "commit_id": str(commit.id), "repo": commit.repo,
        "sha": sha, "url": url, "status": status, "message_id": str(qa_message.id),
    }))
    return commit


async def _push_summary(repo: str, token: str, conv: Conversation, qa_message: Message):
    """PUT a run-summary file via the GitHub contents API. Returns (sha, html_url)."""
    path = f"masp-runs/{conv.id}.md"
    body = f"# Run {conv.id}\n\nQA verdict (approved):\n\n{qa_message.content}\n"
    payload = {
        "message": f"QA approved conversation {conv.id}",
        "content": base64.b64encode(body.encode()).decode(),
        "branch": settings.github_branch,
    }
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.put(
            f"https://api.github.com/repos/{repo}/contents/{path}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            json=payload,
        )
        r.raise_for_status()
        data = r.json()
    return data["commit"]["sha"], data["content"]["html_url"]
