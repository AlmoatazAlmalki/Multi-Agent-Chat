"""Threads + message history (REST). Live messages flow over WebSocket; this is for backfill."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..deps import get_current_user, require_project_member
from ..models import Message, Thread, User
from ..schemas import MessageOut, ThreadOut

router = APIRouter(tags=["threads"])


@router.get("/projects/{project_id}/threads", response_model=list[ThreadOut])
async def list_threads(
    project_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[Thread]:
    await require_project_member(project_id, user, session)
    rows = await session.scalars(
        select(Thread).where(Thread.project_id == project_id).order_by(Thread.created_at.asc())
    )
    return list(rows)


@router.get("/threads/{thread_id}/messages", response_model=list[MessageOut])
async def thread_messages(
    thread_id: UUID,
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[Message]:
    thread = await session.get(Thread, thread_id)
    if thread is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thread not found")
    await require_project_member(thread.project_id, user, session)

    rows = await session.scalars(
        select(Message)
        .where(Message.thread_id == thread_id)
        .order_by(Message.created_at.desc())
        .limit(limit)
    )
    return list(reversed(list(rows)))
