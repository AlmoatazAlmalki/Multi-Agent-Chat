"""Step-3 end-to-end test: agent chain + loop prevention.

Runs against the live stack (keyless => deterministic stub provider, which is exactly what lets us
verify routing + the loop guard without an API key). Two phases:

  Phase A — HALT: send to the user_manager thread with max_hops=2. Assert the chain runs through
            multiple agents (manager -> planner -> architect, agents talking to each other), hop_count
            climbs to the cap, and the orchestrator HALTS with a "routing budget exhausted" notice.
  Phase B — COMPLETE: send with the default budget. Assert the full chain
            (manager -> planner -> architect -> coder -> qa) runs and the conversation completes.

Run:  python backend/scripts/e2e_step3.py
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


async def _run_chain(ws, thread_id, content, max_hops=None):
    """Send one chain message and collect events until the conversation reaches a terminal notice."""
    payload = {"thread_id": thread_id, "content": content}
    if max_hops is not None:
        payload["max_hops"] = max_hops
    await ws.send(json.dumps({"type": "message.send", "payload": payload}))

    agents, max_hop, terminal, halted, system_msgs = set(), -1, None, False, []
    while True:
        ev = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
        t, p = ev["type"], ev["payload"]
        if t == "agent.status":
            agents.add(p["agent_role"])
        elif t == "routing.update":
            max_hop = max(max_hop, p.get("hop_count", -1))
            if p.get("status") == "halted":
                halted = True
            print(f"   routing: {p.get('from')} -> {p.get('to')}  hop={p.get('hop_count')}/{p.get('max_hops')}  [{p.get('status')}]")
        elif t == "message.created" and p.get("sender") == "system":
            system_msgs.append(p["content"])
        elif t == "system.notice":
            text = p.get("text", "")
            if "budget" in text.lower():
                terminal = "halted"; break
            if "complete" in text.lower():
                terminal = "completed"; break
    return {"agents": agents, "max_hop": max_hop, "terminal": terminal,
            "halted": halted, "system_msgs": system_msgs}


async def main() -> int:
    email = f"e2e3_{uuid.uuid4().hex[:8]}@example.com"
    tok = _req("POST", "/auth/register", {"email": email, "display_name": "E2E3", "password": "password123"})
    token = tok["access_token"]
    proj = _req("POST", "/projects", {"name": "E2E3 project"}, token=token)
    pid = proj["id"]
    threads = _req("GET", f"/projects/{pid}/threads", token=token)
    main_thread = next(t for t in threads if t["kind"] == "user_manager")["id"]
    print(f"project {pid}; user_manager thread {main_thread}")

    async with websockets.connect(f"{WS}?token={token}") as ws:
        assert json.loads(await ws.recv())["type"] == "connection.ack"
        await ws.send(json.dumps({"type": "thread.subscribe", "payload": {"thread_id": main_thread}}))
        assert json.loads(await ws.recv())["type"] == "thread.history"

        print("\nPhase A — HALT (max_hops=2):")
        a = await _run_chain(ws, main_thread, "Build a TODO API.", max_hops=2)
        print(f"   agents that ran: {sorted(a['agents'])}; max hop_count={a['max_hop']}; terminal={a['terminal']}")
        assert {"manager", "planner", "architect"} <= a["agents"], a["agents"]
        assert a["max_hop"] == 2, a["max_hop"]
        # `terminal == "halted"` (the system.notice) is the authoritative halt signal; the routing.update
        # [halted] frame is published just after it, so we don't require having drained it here.
        assert a["terminal"] == "halted", a
        assert any("budget" in m.lower() for m in a["system_msgs"]), a["system_msgs"]
        assert "coder" not in a["agents"] and "qa" not in a["agents"], "chain should halt before coder/qa"

        print("\nPhase B — COMPLETE (default budget):")
        b = await _run_chain(ws, main_thread, "Now add auth to it.")
        print(f"   agents that ran: {sorted(b['agents'])}; max hop_count={b['max_hop']}; terminal={b['terminal']}")
        assert {"manager", "planner", "architect", "coder", "qa"} <= b["agents"], b["agents"]
        assert b["terminal"] == "completed", b
        assert b["max_hop"] == 4, b["max_hop"]

    audit = _req("GET", f"/projects/{pid}/audit", token=token)
    actions = {a["action"] for a in audit}
    print(f"\naudit actions: {sorted(actions)}")
    assert {"route.decide", "conversation.halt", "conversation.complete"} <= actions, actions

    print("\nPASS: agent chain runs (agents talk to each other), hop_count climbs, "
          "loop guard halts at the budget, and a full chain completes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
