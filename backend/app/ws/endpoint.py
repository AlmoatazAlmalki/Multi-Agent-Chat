"""The /ws WebSocket endpoint.

Auth happens on the handshake: a JWT is presented as ?token=... (or via a first `auth` frame).
The socket multiplexes all of a user's threads; the client subscribes to individual threads.
User messages are persisted, echoed via Redis (message.created), and enqueued as agent jobs — the
agent's reply comes back asynchronously through the Redis->WS subscriber.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from ..agents.verdict import needs_input
from ..db import SessionLocal
from ..events import (
    AGENT_TYPING,
    C_AGENT_INTERRUPT,
    C_MESSAGE_SEND,
    C_PING,
    C_THREAD_SUBSCRIBE,
    C_THREAD_UNSUBSCRIBE,
    C_TYPING,
    CONNECTION_ACK,
    ERROR,
    MESSAGE_CREATED,
    PONG,
    ROUTING_UPDATE,
    SYSTEM_NOTICE,
    THREAD_HISTORY,
    envelope,
)
from ..config import settings
from ..models import AuditLog, Conversation, Message, ProjectMember, Thread
from ..redis_client import channel_project, channel_thread, enqueue_job, publish, redis_client
from ..security import decode_access_token
from ..serializers import message_payload
from .manager import manager

log = logging.getLogger("ws.endpoint")
router = APIRouter()


async def _authenticate(ws: WebSocket) -> str | None:
    token = ws.query_params.get("token")
    if not token:
        # allow a first frame: {"type":"auth","payload":{"token":"..."}}
        try:
            first = await ws.receive_json()
            token = (first or {}).get("payload", {}).get("token")
        except Exception:  # noqa: BLE001
            return None
    if not token:
        return None
    try:
        return decode_access_token(token)["sub"]
    except (jwt.PyJWTError, KeyError):
        return None


async def _is_member(session, project_id, user_id: str) -> bool:
    row = await session.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == UUID(user_id),
        )
    )
    return row is not None


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    user_id = await _authenticate(ws)
    if user_id is None:
        await ws.close(code=4401)  # unauthorized
        return

    await manager.connect(ws, user_id)
    await manager.send_to_socket(ws, envelope(CONNECTION_ACK, {"user_id": user_id}))

    try:
        while True:
            frame = await ws.receive_json()
            await _handle_frame(ws, user_id, frame or {})
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        log.exception("ws handler error")
    finally:
        await manager.disconnect(ws)


async def _handle_frame(ws: WebSocket, user_id: str, frame: dict) -> None:
    ftype = frame.get("type")
    payload = frame.get("payload") or {}

    if ftype == C_PING:
        await manager.send_to_socket(ws, envelope(PONG, {}))
        return

    if ftype == C_THREAD_SUBSCRIBE:
        await _subscribe(ws, user_id, payload.get("thread_id"))
        return

    if ftype == C_THREAD_UNSUBSCRIBE:
        if payload.get("thread_id"):
            await manager.unsubscribe(ws, str(payload["thread_id"]))
        return

    if ftype == C_MESSAGE_SEND:
        await _message_send(ws, user_id, payload)
        return

    if ftype == C_TYPING:
        tid = payload.get("thread_id")
        if tid:
            await publish(
                redis_client,
                channel_thread(str(tid)),
                envelope(AGENT_TYPING, {"actor": "user", "is_typing": bool(payload.get("is_typing"))}, str(tid)),
            )
        return

    if ftype == C_AGENT_INTERRUPT:
        await _interrupt(user_id, payload)
        return

    await manager.send_to_socket(ws, envelope(ERROR, {"code": 4000, "message": f"unknown type: {ftype}"}))


async def _subscribe(ws: WebSocket, user_id: str, thread_id) -> None:
    if not thread_id:
        return
    async with SessionLocal() as session:
        thread = await session.get(Thread, UUID(str(thread_id)))
        if thread is None or not await _is_member(session, thread.project_id, user_id):
            await manager.send_to_socket(ws, envelope(ERROR, {"code": 4403, "message": "forbidden"}))
            return
        await manager.subscribe(ws, str(thread.id), str(thread.project_id))

        rows = await session.scalars(
            select(Message).where(Message.thread_id == thread.id).order_by(Message.created_at.desc()).limit(50)
        )
        history = [message_payload(m) for m in reversed(list(rows))]
    await manager.send_to_socket(
        ws, envelope(THREAD_HISTORY, {"thread_id": str(thread_id), "messages": history}, str(thread_id))
    )


async def _message_send(ws: WebSocket, user_id: str, payload: dict) -> None:
    thread_id = payload.get("thread_id")
    content = (payload.get("content") or "").strip()
    if not thread_id or not content:
        await manager.send_to_socket(ws, envelope(ERROR, {"code": 4002, "message": "thread_id and content required"}))
        return

    async with SessionLocal() as session:
        thread = await session.get(Thread, UUID(str(thread_id)))
        if thread is None or not await _is_member(session, thread.project_id, user_id):
            await manager.send_to_socket(ws, envelope(ERROR, {"code": 4403, "message": "forbidden"}))
            return

        # user_manager threads kick off a routed agent CHAIN (manager -> planner -> ... -> qa);
        # agent_room threads are a single direct turn with that agent.
        is_chain = thread.kind == "user_manager"
        conv = None
        if is_chain:
            # Resume: if the newest conversation on this thread is paused waiting for the user (its last
            # agent message carried a NEEDS_INPUT marker), attach this reply to THAT conversation and
            # re-run the agent that asked — it continues with full context instead of a fresh, blank chain.
            latest = await session.scalar(
                select(Conversation)
                .where(Conversation.origin_thread == thread.id)
                .order_by(Conversation.created_at.desc())
                .limit(1)
            )
            if latest is not None and latest.status == "active":
                pending = await session.scalar(
                    select(Message)
                    .where(Message.conversation_id == latest.id, Message.sender.notin_(["user", "system"]))
                    .order_by(Message.created_at.desc())
                    .limit(1)
                )
                if pending is not None and needs_input(pending.content) is not None:
                    conv = latest
                    target = pending.sender  # re-run the agent that asked, now with the user's answer

            if conv is None:
                try:
                    requested = int(payload.get("max_hops"))
                except (TypeError, ValueError):
                    requested = settings.max_hops
                max_hops = max(1, min(requested, settings.max_hops))
                target = settings.chain_first_agent
                conv = Conversation(project_id=thread.project_id, origin_thread=thread.id, max_hops=max_hops)
                session.add(conv)
                await session.flush()  # assigns conv.id
        else:
            target = thread.agent_role or "manager"

        msg = Message(
            project_id=thread.project_id,
            thread_id=thread.id,
            conversation_id=conv.id if conv else None,
            sender="user",
            receiver=target,
            sender_user_id=UUID(user_id),
            type="user_message",
            content=content,
        )
        session.add(msg)
        session.add(
            AuditLog(
                project_id=thread.project_id,
                actor="user",
                actor_user_id=UUID(user_id),
                action="message.send",
                entity_type="message",
                entity_id=None,
                payload={"thread_id": str(thread.id), "target": target, "chain": is_chain},
            )
        )
        await session.commit()
        await session.refresh(msg)
        out = message_payload(msg)
        job = {
            "type": "agent_turn",
            "mode": "chain" if is_chain else "single",
            "project_id": str(thread.project_id),
            "thread_id": str(thread.id),
            "conversation_id": str(conv.id) if conv else None,
            "thread_kind": thread.kind,
            "target_role": target,
            "user_message_id": str(msg.id),
        }

    # persist-then-publish: the user's own message echoes back through the bridge
    await publish(redis_client, channel_thread(str(thread_id)), envelope(MESSAGE_CREATED, out, str(thread_id)))
    await enqueue_job(redis_client, job)


async def _interrupt(user_id: str, payload: dict) -> None:
    """User pressed Stop: halt the active conversation. Both `advance_chain` and the worker's
    pre-turn guard check `conv.status`, so flipping it to 'halted' stops the chain after the
    in-flight turn — no further agents run."""
    project_id = payload.get("project_id")
    conversation_id = payload.get("conversation_id")
    if not project_id or not conversation_id:
        return

    async with SessionLocal() as session:
        if not await _is_member(session, UUID(str(project_id)), user_id):
            return
        conv = await session.get(Conversation, UUID(str(conversation_id)))
        if conv is None or conv.status != "active":
            return  # already completed/halted, or unknown — nothing to stop

        conv.status = "halted"
        conv.closed_at = datetime.now(timezone.utc)
        notice = Message(
            project_id=conv.project_id, thread_id=conv.origin_thread, conversation_id=conv.id,
            sender="system", receiver="user", type="system_message",
            content="Conversation stopped by the user.",
        )
        session.add(notice)
        session.add(
            AuditLog(
                project_id=conv.project_id, actor="user", actor_user_id=UUID(user_id),
                action="conversation.halt", entity_type="conversation", entity_id=conv.id,
                payload={"reason": payload.get("reason") or "user_stop"},
            )
        )
        await session.commit()
        await session.refresh(notice)

        pid = str(conv.project_id)
        origin = str(conv.origin_thread)
        cid = str(conv.id)
        hop_count, max_hops = conv.hop_count, conv.max_hops
        notice_payload = message_payload(notice)

    await publish(redis_client, channel_thread(origin),
                  envelope(MESSAGE_CREATED, notice_payload, origin))
    await publish(redis_client, channel_project(pid),
                  envelope(ROUTING_UPDATE, {"project_id": pid, "conversation_id": cid,
                                            "from": None, "to": None, "hop_count": hop_count,
                                            "max_hops": max_hops, "status": "halted"}))
    await publish(redis_client, channel_project(pid),
                  envelope(SYSTEM_NOTICE, {"project_id": pid, "level": "warning",
                                           "text": "Conversation stopped by user.",
                                           "conversation_id": cid}))
