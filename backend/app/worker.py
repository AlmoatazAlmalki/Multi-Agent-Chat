"""Agent worker — Step 3 (real provider-backed agents + chain execution).

Run as a separate process: `python -m app.worker`.

Each job is one agent turn. The worker loads conversation context, resolves the provider for the
role (Claude when a key is set, otherwise the deterministic stub), streams the reply token-by-token
through the Redis->WebSocket bridge, persists it, and — for `chain` jobs — hands control back to the
orchestrator (`advance_chain`) which routes to the next agent and enforces the loop budget.

Transport is unchanged from Step 2; only the "brain" and the chain handoff are new.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from uuid import UUID

from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy import select

from .agents.prompts import system_prompt_for
from .agents.providers import resolve_providers
from .config import settings
from .db import SessionLocal
from .events import AGENT_STATUS, MESSAGE_CREATED, STREAM_DELTA, STREAM_END, STREAM_START, envelope
from .models import Agent, AuditLog, Conversation, Message
from .orchestrator.manager import advance_chain, load_context, next_role
from .orchestrator.router import WORKING_STATUS
from .redis_client import channel_project, channel_thread, make_redis, publish
from .serializers import message_payload

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("worker")


async def _set_agent_status(redis, session, project_id: str, role: str, status: str) -> None:
    agent = await session.scalar(
        select(Agent).where(Agent.project_id == UUID(project_id), Agent.role == role)
    )
    if agent is not None:
        agent.status = status
        agent.status_changed_at = datetime.now(timezone.utc)
        await session.commit()
    await publish(
        redis,
        channel_project(project_id),
        envelope(AGENT_STATUS, {"project_id": project_id, "agent_role": role, "status": status}),
    )


async def _thread_context(session, thread_id: UUID, acting_role: str) -> list[dict]:
    """Provider messages for a direct (single-turn) agent-room chat — last 20 thread messages."""
    rows = await session.scalars(
        select(Message).where(Message.thread_id == thread_id).order_by(Message.created_at.desc()).limit(20)
    )
    out: list[dict] = []
    for m in reversed(list(rows)):
        if not (m.content or "").strip():
            continue
        role = "assistant" if m.sender == acting_role else "user"
        label = "" if m.sender in (acting_role, "user") else f"[{m.sender}]: "
        out.append({"role": role, "content": f"{label}{m.content}"})
    if not out or out[0]["role"] != "user":
        out.insert(0, {"role": "user", "content": "Begin."})
    return out


async def _run_agent_turn(redis, job: dict) -> None:
    project_id = job["project_id"]
    thread_id = job["thread_id"]
    target = job["target_role"]
    mode = job.get("mode", "single")
    conversation_id = job.get("conversation_id")
    conv_uuid = UUID(conversation_id) if conversation_id else None

    receiver = next_role(target) if mode == "chain" else None
    receiver = receiver or "user"
    working = WORKING_STATUS.get(target, "thinking")

    async with SessionLocal() as session:
        # A chain turn whose conversation was halted/completed (e.g. user hit Stop after this job was
        # already queued) must NOT run — otherwise the stopped chain keeps producing agent turns.
        if mode == "chain" and conv_uuid is not None:
            conv = await session.get(Conversation, conv_uuid)
            if conv is None or conv.status != "active":
                log.info("skipping %s turn — conversation %s is %s", target, conv_uuid,
                         conv.status if conv else "missing")
                return

        await _set_agent_status(redis, session, project_id, target, working)

        if conv_uuid is not None:
            messages = await load_context(session, conv_uuid, target)
        else:
            messages = await _thread_context(session, UUID(thread_id), target)

        msg = Message(
            project_id=UUID(project_id), thread_id=UUID(thread_id), conversation_id=conv_uuid,
            sender=target, receiver=receiver, type="agent_message", content="", is_streaming=True,
            parent_id=UUID(job["user_message_id"]) if job.get("user_message_id") else None,
        )
        session.add(msg)
        await session.commit()
        await session.refresh(msg)

        await publish(redis, channel_thread(thread_id),
                      envelope(STREAM_START, {"message_id": str(msg.id), "agent_role": target}, thread_id))

        system = system_prompt_for(target)
        providers = resolve_providers(target)
        parts: list[str] = []
        used = providers[-1].name  # stub is the guaranteed last resort
        for provider in providers:
            try:
                async for chunk in provider.astream(system, messages, role=target):
                    parts.append(chunk)
                    await publish(redis, channel_thread(thread_id),
                                  envelope(STREAM_DELTA, {"message_id": str(msg.id), "delta": chunk}, thread_id))
                used = provider.name
                break
            except Exception as exc:  # noqa: BLE001
                if parts:
                    # already streamed partial output — can't cleanly retry; surface the error and stop.
                    log.exception("provider %s failed mid-stream for role=%s", provider.name, target)
                    err = f"\n\n[provider {provider.name} error: {type(exc).__name__}]"
                    parts.append(err)
                    await publish(redis, channel_thread(thread_id),
                                  envelope(STREAM_DELTA, {"message_id": str(msg.id), "delta": err}, thread_id))
                    used = provider.name
                    break
                # nothing streamed yet — fall back to the next provider in preference.
                log.warning("provider %s unavailable for role=%s (%s); falling back",
                            provider.name, target, type(exc).__name__)

        msg.content = "".join(parts) or "(empty response)"
        msg.is_streaming = False
        session.add(AuditLog(project_id=UUID(project_id), actor=target, action="message.persist",
                             entity_type="message", entity_id=msg.id,
                             payload={"thread_id": thread_id, "provider": used, "mode": mode}))
        await session.commit()
        await session.refresh(msg)

        await publish(redis, channel_thread(thread_id),
                      envelope(STREAM_END, {"message_id": str(msg.id)}, thread_id))
        await publish(redis, channel_thread(thread_id),
                      envelope(MESSAGE_CREATED, message_payload(msg), thread_id))
        await _set_agent_status(redis, session, project_id, target, "idle")

        if mode == "chain" and conv_uuid is not None:
            await advance_chain(session, redis, conv_uuid, target)


async def main() -> None:
    client = make_redis()
    log.info("worker up; polling %s", settings.job_queue_key)
    try:
        while True:
            # Non-blocking RPOP + short sleep (redis-py 8 blocking pops impose an internal ~5s read
            # deadline on an empty queue). FIFO preserved: producer LPUSHes, we RPOP the tail.
            try:
                raw = await client.rpop(settings.job_queue_key)
            except (RedisConnectionError, RedisTimeoutError, asyncio.TimeoutError, OSError) as exc:
                log.warning("redis error (%s); retrying in 1s", type(exc).__name__)
                await asyncio.sleep(1)
                continue
            if raw is None:
                await asyncio.sleep(0.3)
                continue
            try:
                job = json.loads(raw)
            except ValueError:
                log.warning("bad job payload: %r", raw)
                continue
            if job.get("type") == "agent_turn":
                try:
                    await _run_agent_turn(client, job)
                except Exception:  # noqa: BLE001
                    log.exception("agent turn failed for job=%s", job)
            else:
                log.warning("unknown job type: %s", job.get("type"))
    finally:
        await client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
