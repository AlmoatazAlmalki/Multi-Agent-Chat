"""End-to-end smoke test against the running stack.

Exercises the REAL data path: register -> create project (provisions agents+threads) -> open WS
-> subscribe to an agent room -> send a message -> receive the user echo + the worker's streamed
reply (stream.start/delta*/end + final message.created) + agent.status transitions. Then confirms
persistence via REST (message history + audit log).

Run with the venv python:  python backend/scripts/e2e_smoke.py
"""
from __future__ import annotations

import asyncio
import json
import urllib.request
import uuid

import websockets

BASE = "http://localhost:8000"
WS = "ws://localhost:8000/ws"


def _req(method: str, path: str, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"content-type": "application/json"}
    if token:
        headers["authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


async def main() -> int:
    email = f"e2e_{uuid.uuid4().hex[:8]}@example.com"
    print(f"1) register {email}")
    tok = _req("POST", "/auth/register", {"email": email, "display_name": "E2E", "password": "password123"})
    token = tok["access_token"]
    print("   got JWT, user id:", tok["user"]["id"])

    print("2) create project")
    proj = _req("POST", "/projects", {"name": "E2E project"}, token=token)
    pid = proj["id"]
    print("   project id:", pid)

    threads = _req("GET", f"/projects/{pid}/threads", token=token)
    agents = _req("GET", f"/projects/{pid}/agents", token=token)
    print(f"   provisioned {len(threads)} threads, {len(agents)} agents:",
          ", ".join(sorted(a["role"] for a in agents)))
    coder_room = next(t for t in threads if t["kind"] == "agent_room" and t["agent_role"] == "coder")
    tid = coder_room["id"]
    print("   using coder room thread:", tid)

    print("3) open WebSocket and run the chat round-trip")
    events: list[dict] = []
    async with websockets.connect(f"{WS}?token={token}") as ws:
        ack = json.loads(await ws.recv())
        assert ack["type"] == "connection.ack", ack
        print("   <-", ack["type"])

        await ws.send(json.dumps({"type": "thread.subscribe", "payload": {"thread_id": tid}}))
        hist = json.loads(await ws.recv())
        assert hist["type"] == "thread.history", hist
        print(f"   <- thread.history ({len(hist['payload']['messages'])} msgs)")

        await ws.send(json.dumps({"type": "message.send",
                                  "payload": {"thread_id": tid, "content": "Validate the signup form please"}}))

        deltas = 0
        final_reply = None
        try:
            while True:
                ev = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
                events.append(ev)
                t = ev["type"]
                if t == "stream.delta":
                    deltas += 1
                elif t == "agent.status":
                    print(f"   <- agent.status: {ev['payload']['agent_role']} = {ev['payload']['status']}")
                elif t in ("message.created", "stream.start", "stream.end"):
                    print(f"   <- {t}", ("(" + ev['payload'].get('sender', '') + ")") if t == "message.created" else "")
                if t == "message.created" and ev["payload"].get("sender") == "coder" and not ev["payload"].get("is_streaming"):
                    final_reply = ev["payload"]
                    break
        except asyncio.TimeoutError:
            print("   !! timed out waiting for the streamed reply")

    print(f"   collected {len(events)} events, {deltas} stream deltas")
    assert deltas > 0, "no streaming deltas received"
    assert final_reply is not None, "no final agent reply received"
    print("   final reply preview:", final_reply["content"][:70].replace("\n", " "), "...")

    print("4) confirm persistence via REST")
    msgs = _req("GET", f"/threads/{tid}/messages", token=token)
    audit = _req("GET", f"/projects/{pid}/audit", token=token)
    senders = [m["sender"] for m in msgs]
    print(f"   {len(msgs)} messages persisted (senders: {senders})")
    print(f"   {len(audit)} audit entries (actions: {sorted({a['action'] for a in audit})})")
    assert "user" in senders and "coder" in senders, senders

    print("\nPASS: full pipeline verified (REST + WS + Redis bridge + worker streaming + persistence)")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
