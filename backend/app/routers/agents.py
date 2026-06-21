"""Agents — current status per project (drives the UI status pills)."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..deps import get_current_user, require_project_member
from ..models import Agent, User
from ..schemas import AgentOut

router = APIRouter(tags=["agents"])


@router.get("/projects/{project_id}/agents", response_model=list[AgentOut])
async def list_agents(
    project_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[Agent]:
    await require_project_member(project_id, user, session)
    rows = await session.scalars(select(Agent).where(Agent.project_id == project_id))
    return list(rows)
