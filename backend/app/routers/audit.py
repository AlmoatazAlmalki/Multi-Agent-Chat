"""Audit log — read-only trace of everything that happened in a project (critical rule)."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..deps import get_current_user, require_project_member
from ..models import AuditLog, User
from ..schemas import AuditOut

router = APIRouter(tags=["audit"])


@router.get("/projects/{project_id}/audit", response_model=list[AuditOut])
async def list_audit(
    project_id: UUID,
    limit: int = Query(100, ge=1, le=500),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[AuditLog]:
    await require_project_member(project_id, user, session)
    rows = await session.scalars(
        select(AuditLog)
        .where(AuditLog.project_id == project_id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    return list(rows)
