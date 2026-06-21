"""Redis connection + helpers.

Redis plays two roles (see docs/01-architecture.md §3):
  1. Job queue  — a Redis list (`settings.job_queue_key`) the orchestrator/worker BRPOPs.
  2. Pub/sub bus — channels `thread:{id}` and `project:{id}` that bridge worker -> WS server.

`from_url` is lazy: no socket is opened until the first command, so importing is safe offline.
"""
from __future__ import annotations

import json

import redis.asyncio as aioredis

from .config import settings


def make_redis() -> "aioredis.Redis":
    """Create a Redis client (decode_responses so channels/payloads are str)."""
    return aioredis.from_url(settings.redis_url, decode_responses=True)


# Shared client for the API process (the worker creates its own).
redis_client = make_redis()


def channel_thread(thread_id: str) -> str:
    return f"thread:{thread_id}"


def channel_project(project_id: str) -> str:
    return f"project:{project_id}"


async def publish(redis: "aioredis.Redis", channel: str, envelope: dict) -> None:
    """Publish a fully-formed event envelope to a pub/sub channel."""
    await redis.publish(channel, json.dumps(envelope))


async def enqueue_job(redis: "aioredis.Redis", job: dict) -> None:
    """Push an agent-execution job onto the queue (LPUSH; worker BRPOPs the tail = FIFO)."""
    await redis.lpush(settings.job_queue_key, json.dumps(job))
