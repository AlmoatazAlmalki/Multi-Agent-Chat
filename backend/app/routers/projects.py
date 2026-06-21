"""Projects. Creating a project also provisions its agents and the thread set (the rooms model).

On create we materialize:
  * 5 agents (manager, planner, architect, coder, qa), status=idle
  * 1 `user_manager` thread (the user's main conversation)
  * 4 `agent_room` threads (one per non-manager agent) for direct user<->agent chat
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..deps import get_current_user, require_project_member
from ..models import Agent, AuditLog, Project, ProjectMember, Thread, User
from ..schemas import ProjectCreate, ProjectOut

router = APIRouter(prefix="/projects", tags=["projects"])

_ROOM_AGENTS = ("planner", "architect", "coder", "qa")
_ALL_AGENTS = ("manager",) + _ROOM_AGENTS


@router.get("", response_model=list[ProjectOut])
async def list_projects(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[Project]:
    rows = await session.scalars(
        select(Project)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(ProjectMember.user_id == user.id)
        .order_by(Project.created_at.desc())
    )
    return list(rows)


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(
    body: ProjectCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Project:
    project = Project(
        owner_id=user.id, name=body.name, description=body.description, github_repo=body.github_repo
    )
    session.add(project)
    await session.flush()  # assigns project.id

    session.add(ProjectMember(project_id=project.id, user_id=user.id, role="owner"))

    for role in _ALL_AGENTS:
        session.add(Agent(project_id=project.id, role=role, status="idle"))

    session.add(Thread(project_id=project.id, kind="user_manager", title="Main"))
    for role in _ROOM_AGENTS:
        session.add(Thread(project_id=project.id, kind="agent_room", agent_role=role, title=role.capitalize()))

    session.add(
        AuditLog(
            project_id=project.id,
            actor="user",
            actor_user_id=user.id,
            action="project.create",
            entity_type="project",
            entity_id=project.id,
            payload={"name": project.name},
        )
    )

    await session.commit()
    await session.refresh(project)
    return project


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(
    project_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Project:
    await require_project_member(project_id, user, session)
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project
