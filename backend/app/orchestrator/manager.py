"""The Manager/orchestrator: routes a user request through the agent chain and enforces the loop
budget. All agent-to-agent communication goes through here, and every decision is audited.

Chain (the spec's Planner -> Architect -> Coder -> QA, kicked off by the Manager):
    manager -> planner -> architect -> coder -> qa -> (done)

Loop prevention: `conversations.hop_count` counts handoffs. We HALT before exceeding `max_hops`
(the schema CHECK is `hop_count <= max_hops`, so we must never write a larger value).
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..agents.verdict import detect_verdict, needs_input
from ..events import AGENT_STATUS, MESSAGE_CREATED, ROUTING_UPDATE, SYSTEM_NOTICE, envelope
from ..integrations.email import notify
from ..integrations.github import record_commit
from ..models import Agent, AuditLog, Conversation, Message
from ..redis_client import channel_project, channel_thread, enqueue_job, publish
from ..serializers import message_payload

# Linear handoff order. `None` terminates the chain (QA is terminal).
CHAIN_NEXT: dict[str, str | None] = {
    "manager": "planner",
    "planner": "architect",
    "architect": "coder",
    "coder": "qa",
    "qa": None,
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def load_context(session: AsyncSession, conversation_id: UUID, acting_role: str) -> list[dict]:
    """Build the provider `messages` array from prior conversation messages.

    The acting agent's own prior messages map to `assistant`; everything else (the user and other
    agents) folds into `user` turns as a labeled transcript. Always starts with a user turn.
    """
    rows = await session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc())
    )
    messages: list[dict] = []
    for m in rows:
        if not (m.content or "").strip():
            continue
        if m.sender == acting_role:
            messages.append({"role": "assistant", "content": m.content})
        else:
            label = "user" if m.sender == "user" else m.sender
            messages.append({"role": "user", "content": f"[{label}]: {m.content}"})
    if not messages or messages[0]["role"] != "user":
        messages.insert(0, {"role": "user", "content": "Begin."})
    return messages


def next_role(current_role: str) -> str | None:
    return CHAIN_NEXT.get(current_role)


async def advance_chain(session: AsyncSession, redis, conversation_id: UUID, current_role: str) -> None:
    """Called after an agent completes its turn in a chain. Decides the next hop, enforcing the loop
    budget, and either enqueues the next agent, completes the conversation, or halts it."""
    conv = await session.get(Conversation, conversation_id)
    if conv is None or conv.status != "active":
        return

    # "agent finishes task" — one of the spec's four email triggers, recorded per completed turn.
    await notify(session, conv, "task_finished", f"{current_role} finished its turn",
                 f"Agent {current_role} completed its turn in conversation {conv.id}.")

    target = next_role(current_role)
    pid = str(conv.project_id)

    # Terminal: chain finished cleanly. QA's verdict drives GitHub + email (Step 5). Integrations
    # run ONLY here (clean completion) — never in the halt branch below.
    if target is None:
        qa_msg = await session.scalar(
            select(Message)
            .where(Message.conversation_id == conv.id, Message.sender == "qa")
            .order_by(Message.created_at.desc())
            .limit(1)
        )
        verdict = detect_verdict(qa_msg.content) if qa_msg else None
        if verdict == "approve" and qa_msg is not None:
            await record_commit(session, redis, conv, qa_msg)
            await notify(session, conv, "github_push_succeeded", "Build pushed",
                         f"QA approved; the build was committed for conversation {conv.id}.")
            await notify(session, conv, "project_completed", "Task complete",
                         f"The agent chain finished successfully for conversation {conv.id}.")
        elif verdict == "reject" and qa_msg is not None:
            await notify(session, conv, "bug_detected", "QA rejected the build",
                         f"QA reported a blocker for conversation {conv.id}:\n\n{qa_msg.content}")

        conv.status = "completed"
        conv.closed_at = _now()
        session.add(_audit(conv, current_role, "conversation.complete",
                           {"hops": conv.hop_count, "verdict": verdict}))
        await session.commit()
        await publish(redis, channel_project(pid),
                      envelope(SYSTEM_NOTICE, {"project_id": pid, "level": "info",
                                               "text": "Conversation complete.",
                                               "conversation_id": str(conv.id)}))
        return

    # Pause-for-input: if the agent explicitly asked the user for a decision/missing requirement
    # (`NEEDS_INPUT:` marker), stop the chain HERE — no next agent is enqueued, so no more tokens are
    # spent. The conversation stays 'active' so the user's reply attaches to it and resumes with full
    # context (see ws/endpoint._message_send).
    last_msg = await session.scalar(
        select(Message)
        .where(Message.conversation_id == conv.id, Message.sender == current_role)
        .order_by(Message.created_at.desc())
        .limit(1)
    )
    if last_msg is not None and needs_input(last_msg.content) is not None:
        agent = await session.scalar(
            select(Agent).where(Agent.project_id == conv.project_id, Agent.role == current_role)
        )
        if agent is not None:
            agent.status = "waiting"
            agent.status_changed_at = _now()
        notice = Message(
            project_id=conv.project_id, thread_id=conv.origin_thread, conversation_id=conv.id,
            sender="system", receiver="user", type="system_message",
            content="⏸ Paused — the team needs your input before continuing (this saves tokens). "
                    "Reply above to continue where it left off.",
        )
        session.add(notice)
        session.add(_audit(conv, current_role, "conversation.await_input", {"role": current_role}))
        await session.commit()
        await session.refresh(notice)
        await publish(redis, channel_thread(str(conv.origin_thread)),
                      envelope(MESSAGE_CREATED, message_payload(notice), str(conv.origin_thread)))
        await publish(redis, channel_project(pid),
                      envelope(AGENT_STATUS, {"project_id": pid, "agent_role": current_role, "status": "waiting"}))
        await publish(redis, channel_project(pid),
                      envelope(ROUTING_UPDATE, {"project_id": pid, "conversation_id": str(conv.id),
                                                "from": current_role, "to": None,
                                                "hop_count": conv.hop_count, "max_hops": conv.max_hops,
                                                "status": "awaiting"}))
        return

    # Loop guard: halt BEFORE the hop count would exceed max_hops (CHECK hop_count <= max_hops).
    if conv.hop_count + 1 > conv.max_hops:
        conv.status = "halted"
        conv.closed_at = _now()
        notice = Message(
            project_id=conv.project_id, thread_id=conv.origin_thread, conversation_id=conv.id,
            sender="system", receiver="user", type="system_message",
            content=f"Routing budget exhausted after {conv.hop_count} hops (max {conv.max_hops}). "
                    f"Halting to prevent an agent loop.",
        )
        session.add(notice)
        session.add(_audit(conv, "manager", "conversation.halt",
                           {"hop_count": conv.hop_count, "max_hops": conv.max_hops}))
        await session.commit()
        await session.refresh(notice)
        await publish(redis, channel_thread(str(conv.origin_thread)),
                      envelope(MESSAGE_CREATED, message_payload(notice), str(conv.origin_thread)))
        await publish(redis, channel_project(pid),
                      envelope(SYSTEM_NOTICE, {"project_id": pid, "level": "warning",
                                               "text": "Routing budget exhausted.",
                                               "conversation_id": str(conv.id)}))
        await publish(redis, channel_project(pid),
                      envelope(ROUTING_UPDATE, {"project_id": pid, "conversation_id": str(conv.id),
                                                "from": current_role, "to": None,
                                                "hop_count": conv.hop_count,
                                                "max_hops": conv.max_hops, "status": "halted"}))
        return

    # Normal handoff.
    conv.hop_count += 1
    session.add(_audit(conv, "manager", "route.decide", {"from": current_role, "to": target,
                                                          "hop_count": conv.hop_count}))
    await session.commit()
    await publish(redis, channel_project(pid),
                  envelope(ROUTING_UPDATE, {"project_id": pid, "conversation_id": str(conv.id),
                                            "from": current_role, "to": target,
                                            "hop_count": conv.hop_count,
                                            "max_hops": conv.max_hops, "status": "active"}))
    await enqueue_job(redis, {
        "type": "agent_turn", "mode": "chain",
        "project_id": pid, "thread_id": str(conv.origin_thread),
        "conversation_id": str(conv.id), "target_role": target, "thread_kind": "user_manager",
    })


def _audit(conv: Conversation, actor: str, action: str, payload: dict) -> AuditLog:
    return AuditLog(project_id=conv.project_id, actor=actor, action=action,
                    entity_type="conversation", entity_id=conv.id, payload=payload)
