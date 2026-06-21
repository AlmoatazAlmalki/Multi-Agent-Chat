"""Commits — read-only listing (population happens in Step 5: GitHub integration)."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..deps import get_current_user, require_project_member
from ..models import Commit, User
from ..schemas import CommitOut

router = APIRouter(tags=["commits"])


@router.get("/projects/{project_id}/commits", response_model=list[CommitOut])
async def list_commits(
    project_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[Commit]:
    await require_project_member(project_id, user, session)
    rows = await session.scalars(
        select(Commit).where(Commit.project_id == project_id).order_by(Commit.created_at.desc())
    )
    return list(rows)
