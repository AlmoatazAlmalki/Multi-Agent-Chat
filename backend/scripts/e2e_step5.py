"""Step-5 end-to-end: QA-approval-driven GitHub commit + email notifications.

Keyless/degraded mode (no GITHUB_TOKEN, no SMTP) — the verifiable path is the *recorded* one:
commits row with status `committed`, a `commit.created` event, a chat commit note, and queued emails.

  Phase APPROVE: normal message -> chain -> QA APPROVE -> commit.created (status committed) + chat note.
  Phase REJECT:  message containing "reject" -> QA REJECT -> NO commit, conversation still completes.

Emails (no REST endpoint) are asserted separately via psql — see the companion check in the runner.
Run:  python backend/scripts/e2e_step5.py
"""
from __future__ import annotations

import asyncio
import json
import urllib.request
import uuid

import websockets

BASE = "http://localhost:8000"
WS = "ws://localhost:8000/ws"


def _req(method, path, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"content-type": "application/json"}
    if token:
        headers["authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


async def _run(ws, thread_id, content):
    await ws.send(json.dumps({"type": "message.send", "payload": {"thread_id": thread_id, "content": content}}))
    commits, sys_msgs = [], []
    while True:
        ev = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
        t, p = ev["type"], ev["payload"]
        if t == "commit.created":
            commits.append(p)
        elif t == "message.created" and p.get("sender") == "system":
            sys_msgs.append(p["content"])
        elif t == "system.notice" and "complete" in (p.get("text", "").lower()):
            break
    return commits, sys_msgs


async def main() -> int:
    email = f"e2e5_{uuid.uuid4().hex[:8]}@example.com"
    token = _req("POST", "/auth/register", {"email": email, "display_name": "E2E5", "password": "password123"})["access_token"]
    pid = _req("POST", "/projects", {"name": "E2E5 project"}, token=token)["id"]
    threads = _req("GET", f"/projects/{pid}/threads", token=token)
    main_thread = next(t for t in threads if t["kind"] == "user_manager")["id"]
    print(f"project {pid}")

    async with websockets.connect(f"{WS}?token={token}") as ws:
        assert json.loads(await ws.recv())["type"] == "connection.ack"
        await ws.send(json.dumps({"type": "thread.subscribe", "payload": {"thread_id": main_thread}}))
        assert json.loads(await ws.recv())["type"] == "thread.history"

        print("\nPhase APPROVE:")
        commits, sys_msgs = await _run(ws, main_thread, "Build a TODO API with add and list.")
        print(f"   commit.created events: {[c['status'] for c in commits]}")
        assert len(commits) == 1, commits
        assert commits[0]["status"] == "committed", commits  # 'committed' (recorded), not 'pushed' (no token)
        assert any("commit recorded" in m.lower() for m in sys_msgs), sys_msgs

        print("\nPhase REJECT:")
        commits2, _ = await _run(ws, main_thread, "Build another thing but please reject it.")
        print(f"   commit.created events: {len(commits2)} (expected 0)")
        assert len(commits2) == 0, commits2  # rejection must NOT commit

    rest_commits = _req("GET", f"/projects/{pid}/commits", token=token)
    print(f"\nREST /commits: {len(rest_commits)} commit(s), statuses={[c['status'] for c in rest_commits]}")
    assert len(rest_commits) == 1 and rest_commits[0]["status"] == "committed", rest_commits

    print(f"\nPASS: approve -> 1 recorded commit (committed) + chat note; reject -> 0 commits. project_id={pid}")
    # email assertions run via psql in the companion check (no email REST endpoint).
    print(f"PROJECT_ID={pid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
