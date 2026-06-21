"""In-process connection registry for one WS server instance.

Maps thread_id -> local sockets and project_id -> local sockets. The global Redis subscriber
(subscriber.py) receives events for ALL threads/projects and asks this manager to fan them out to
the sockets that this particular instance holds. This keeps the design horizontally scalable: any
number of WS server instances can each run their own manager + subscriber.
"""
from __future__ import annotations

import asyncio
from collections import defaultdict

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        self._thread_subs: dict[str, set[WebSocket]] = defaultdict(set)
        self._project_subs: dict[str, set[WebSocket]] = defaultdict(set)
        self._meta: dict[WebSocket, dict] = {}
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket, user_id: str) -> None:
        await ws.accept()
        async with self._lock:
            self._meta[ws] = {"user_id": user_id, "threads": set(), "projects": set()}

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            meta = self._meta.pop(ws, None)
            if not meta:
                return
            for tid in meta["threads"]:
                self._thread_subs[tid].discard(ws)
            for pid in meta["projects"]:
                self._project_subs[pid].discard(ws)

    async def subscribe(self, ws: WebSocket, thread_id: str, project_id: str) -> None:
        async with self._lock:
            self._thread_subs[thread_id].add(ws)
            self._project_subs[project_id].add(ws)
            meta = self._meta.get(ws)
            if meta:
                meta["threads"].add(thread_id)
                meta["projects"].add(project_id)

    async def unsubscribe(self, ws: WebSocket, thread_id: str) -> None:
        async with self._lock:
            self._thread_subs[thread_id].discard(ws)
            meta = self._meta.get(ws)
            if meta:
                meta["threads"].discard(thread_id)

    def user_id_of(self, ws: WebSocket) -> str | None:
        meta = self._meta.get(ws)
        return meta["user_id"] if meta else None

    async def send_to_thread(self, thread_id: str, message: dict) -> None:
        await self._broadcast(list(self._thread_subs.get(thread_id, ())), message)

    async def send_to_project(self, project_id: str, message: dict) -> None:
        await self._broadcast(list(self._project_subs.get(project_id, ())), message)

    async def send_to_socket(self, ws: WebSocket, message: dict) -> None:
        await self._broadcast([ws], message)

    async def _broadcast(self, sockets: list[WebSocket], message: dict) -> None:
        dead: list[WebSocket] = []
        for ws in sockets:
            try:
                await ws.send_json(message)
            except Exception:  # noqa: BLE001 — drop broken sockets, keep fanning out
                dead.append(ws)
        for ws in dead:
            await self.disconnect(ws)


manager = ConnectionManager()
