"""The Redis -> WebSocket bridge (load-bearing piece from docs/01-architecture.md §3).

A single background task per WS-server instance PSUBSCRIBEs to `thread:*` and `project:*`. Every
event a worker/orchestrator publishes arrives here and is fanned out to local sockets via the
connection manager. Started/stopped from the FastAPI lifespan (main.py).
"""
from __future__ import annotations

import asyncio
import json
import logging

from ..redis_client import make_redis
from .manager import manager

log = logging.getLogger("ws.subscriber")


async def run_subscriber(stop: asyncio.Event) -> None:
    redis = make_redis()
    pubsub = redis.pubsub()
    await pubsub.psubscribe("thread:*", "project:*")
    log.info("Redis->WS subscriber listening on thread:* and project:*")
    try:
        while not stop.is_set():
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if msg is None:
                continue
            try:
                channel: str = msg["channel"]
                data = json.loads(msg["data"])
            except (KeyError, ValueError, TypeError):
                log.warning("dropping malformed pub/sub message: %r", msg)
                continue

            if channel.startswith("thread:"):
                await manager.send_to_thread(channel.split(":", 1)[1], data)
            elif channel.startswith("project:"):
                await manager.send_to_project(channel.split(":", 1)[1], data)
    finally:
        await pubsub.aclose()
        await redis.aclose()
        log.info("Redis->WS subscriber stopped")
