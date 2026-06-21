"""WebSocket event envelope construction + event-type constants.

Every realtime frame (both directions) is `{type, thread_id, payload, ts}` — see
docs/03-websocket-design.md §2. Producers build envelopes with `envelope(...)` and publish them
to Redis; the WS server's subscriber fans them out unchanged.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def envelope(event_type: str, payload: dict, thread_id: Optional[str] = None) -> dict:
    return {"type": event_type, "thread_id": thread_id, "payload": payload, "ts": _now_iso()}


# Server -> client event types
CONNECTION_ACK = "connection.ack"
THREAD_HISTORY = "thread.history"
MESSAGE_CREATED = "message.created"
AGENT_TYPING = "agent.typing"
STREAM_START = "stream.start"
STREAM_DELTA = "stream.delta"
STREAM_END = "stream.end"
AGENT_STATUS = "agent.status"
ROUTING_UPDATE = "routing.update"
COMMIT_CREATED = "commit.created"
SYSTEM_NOTICE = "system.notice"
ERROR = "error"
PONG = "pong"

# Client -> server event types
C_AUTH = "auth"
C_THREAD_SUBSCRIBE = "thread.subscribe"
C_THREAD_UNSUBSCRIBE = "thread.unsubscribe"
C_MESSAGE_SEND = "message.send"
C_AGENT_INTERRUPT = "agent.interrupt"
C_TYPING = "typing"
C_PING = "ping"
