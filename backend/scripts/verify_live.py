"""Live verification with REAL provider keys: send one message, print each agent's actual reply,
and assert none are stubbed. Architect should run on OpenAI, the rest on Claude.

Real calls are slow (model latency), so timeouts are generous. One message = 5 real calls.
Run:  python backend/scripts/verify_live.py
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
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode())


async def main() -> int:
    email = f"live_{uuid.uuid4().hex[:8]}@example.com"
    token = _req("POST", "/auth/register", {"email": email, "display_name": "Live", "password": "password123"})["access_token"]
    pid = _req("POST", "/projects", {"name": "Live test"}, token=token)["id"]
    threads = _req("GET", f"/projects/{pid}/threads", token=token)
    main_thread = next(t for t in threads if t["kind"] == "user_manager")["id"]
    print(f"project {pid} — sending one message (5 real model calls, please wait)…\n")

    finals: dict[str, str] = {}
    async with websockets.connect(f"{WS}?token={token}", max_size=None) as ws:
        assert json.loads(await ws.recv())["type"] == "connection.ack"
        await ws.send(json.dumps({"type": "thread.subscribe", "payload": {"thread_id": main_thread}}))
        assert json.loads(await ws.recv())["type"] == "thread.history"
        await ws.send(json.dumps({"type": "message.send",
                                  "payload": {"thread_id": main_thread,
                                              "content": "Design and build a tiny TODO API with add and list endpoints."}}))
        while True:
            ev = json.loads(await asyncio.wait_for(ws.recv(), timeout=180))
            t, p = ev["type"], ev["payload"]
            if t == "message.created" and not p.get("is_streaming") and p.get("sender") not in ("user",):
                finals[p["sender"]] = p.get("content", "")
            elif t == "agent.status":
                print(f"  · {p['agent_role']}: {p['status']}")
            elif t == "system.notice" and "complete" in (p.get("text", "").lower()):
                break

    print("\n=== final replies (first line each) ===")
    for role in ["manager", "planner", "architect", "coder", "qa"]:
        c = finals.get(role, "(none)")
        first = c.strip().splitlines()[0] if c.strip() else "(empty)"
        print(f"  {role:9s}: {first[:140]}")

    stubbed = [r for r, c in finals.items() if c.strip().startswith("[stub:")]
    print(f"\nstubbed roles: {stubbed or 'NONE'}")
    assert not stubbed, f"still stubbed: {stubbed} — keys not picked up?"
    print(f"\nPASS: real provider responses. project_id={pid}")
    print(f"PROJECT_ID={pid}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
