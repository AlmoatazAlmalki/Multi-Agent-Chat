"""Projects. Creating a project also provisions its agents and the thread set (the rooms model).

On create we materialize:
  * 5 agents (manager, planner, architect, coder, qa), status=idle
  * 1 `user_manager` thread (the user's main conversation)
  * 4 `agent_room` threads (one per non-manager agent) for direct user<->agent chat
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..crypto import decrypt
from ..db import get_session
from ..deps import get_current_user, require_project_member
from ..integrations.github import create_user_repo
from ..models import Agent, AuditLog, Project, ProjectMember, Thread, User
from ..schemas import ProjectCreate, ProjectOut, ProjectUpdate

log = logging.getLogger("routers.projects")
router = APIRouter(prefix="/projects", tags=["projects"])

_ROOM_AGENTS = ("planner", "architect", "coder", "qa")
_ALL_AGENTS = ("manager",) + _ROOM_AGENTS


def _slugify(name: str, fallback: str) -> str:
    """GitHub repo name from a project name. Arabic/emoji/empty names collapse to `fallback`."""
    s = re.sub(r"[^a-zA-Z0-9._-]+", "-", name.strip()).strip("-._").lower()
    return s[:90] or fallback


async def _provision_repo(project: Project, owner: User, private: bool) -> None:
    """Best-effort: create a repo under the OWNER's GitHub account and set project.github_repo.
    Never raises — a failure just leaves the project without a repo (owner can connect/retry later)."""
    if not owner.github_token_enc:
        return
    try:
        token = decrypt(owner.github_token_enc)
    except Exception:  # noqa: BLE001
        log.warning("cannot decrypt github token for %s", owner.id)
        return
    base = _slugify(project.name, f"masp-{str(project.id)[:8]}")
    for attempt in range(4):
        candidate = base if attempt == 0 else f"{base}-{attempt + 1}"
        try:
            full_name, _url = await create_user_repo(token, candidate, private, project.description or "")
            project.github_repo = full_name
            return
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 422:  # name taken / invalid — try the next suffix
                continue
            log.warning("repo create failed (%s) for project %s", exc.response.status_code, project.id)
            return
        except httpx.HTTPError as exc:
            log.warning("repo create errored (%s) for project %s", type(exc).__name__, project.id)
            return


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

    # Auto-provision a GitHub repo under the OWNER's account (no-op if they haven't connected GitHub).
    await _provision_repo(project, user, body.private)

    session.add(
        AuditLog(
            project_id=project.id,
            actor="user",
            actor_user_id=user.id,
            action="project.create",
            entity_type="project",
            entity_id=project.id,
            payload={"name": project.name, "github_repo": project.github_repo},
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


@router.patch("/{project_id}", response_model=ProjectOut)
async def update_project(
    project_id: UUID,
    body: ProjectUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Project:
    """Rename / edit a project. Any project member may edit."""
    await require_project_member(project_id, user, session)
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    fields = body.model_dump(exclude_unset=True)
    for key, value in fields.items():
        setattr(project, key, value)
    if fields:
        project.updated_at = datetime.now(timezone.utc)

    session.add(
        AuditLog(
            project_id=project.id,
            actor="user",
            actor_user_id=user.id,
            action="project.update",
            entity_type="project",
            entity_id=project.id,
            payload={"fields": list(fields.keys())},
        )
    )

    await session.commit()
    await session.refresh(project)
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Delete a project. Owner only. Cascades to agents, threads, messages, commits (see init.sql)."""
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    if project.owner_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only the project owner can delete it"
        )
    await session.delete(project)
    await session.commit()
