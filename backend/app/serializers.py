"""Plain-dict serializers for WebSocket/Redis payloads (UUID->str, datetime->ISO).

Used where a JSON-safe dict is needed directly (publishing to Redis), independent of the
pydantic response models used by the REST layer.
"""
from __future__ import annotations

from .models import Agent, Message


def _iso(dt) -> str | None:
    return dt.isoformat() if dt is not None else None


def message_payload(m: Message) -> dict:
    return {
        "id": str(m.id),
        "project_id": str(m.project_id),
        "thread_id": str(m.thread_id),
        "conversation_id": str(m.conversation_id) if m.conversation_id else None,
        "sender": m.sender,
        "receiver": m.receiver,
        "type": m.type,
        "content": m.content,
        "is_streaming": m.is_streaming,
        "created_at": _iso(m.created_at),
    }


def agent_status_payload(a: Agent) -> dict:
    return {
        "project_id": str(a.project_id),
        "agent_role": a.role,
        "status": a.status,
    }
