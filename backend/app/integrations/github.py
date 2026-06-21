"""GitHub integration. On QA approval the Manager records a commit and, when a token + repo are
configured, pushes a run-summary file via the GitHub contents API. Status uses the schema enum
exactly: `committed` = recorded (no token), `pushed` = real push succeeded, `failed` = push errored.
"""
from __future__ import annotations

import base64
import logging

import httpx

from ..config import settings
from ..events import COMMIT_CREATED, MESSAGE_CREATED, envelope
from ..models import AuditLog, Commit, Conversation, Message, Project
from ..redis_client import channel_project, channel_thread, publish

log = logging.getLogger("integrations.github")


async def record_commit(session, redis, conv: Conversation, qa_message: Message) -> Commit:
    """Called only on a QA APPROVE. Records a commit (and pushes if configured), then surfaces it in
    chat and via a commit.created event."""
    project = await session.get(Project, conv.project_id)
    repo = (project.github_repo if project else None) or settings.github_default_repo
    token = settings.github_token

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
        repo=repo or "(no repo configured)", branch=settings.github_branch,
        commit_message=f"QA approved conversation {conv.id}",
        sha=sha, url=url, status=status, author="qa",
    )
    session.add(commit)
    session.add(AuditLog(project_id=conv.project_id, actor="qa", action="commit.push",
                         entity_type="commit", payload={"status": status, "repo": repo, "error": error}))
    await session.flush()  # assigns commit.id

    summary = f"✅ Commit recorded for {repo or '(no repo)'} — status: {status}"
    if url:
        summary += f"\n{url}"
    elif not token:
        summary += " (no GITHUB_TOKEN configured — recorded only)"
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
