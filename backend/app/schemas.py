"""Pydantic v2 request/response models and the WebSocket event envelope."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


# ---------- Auth ----------
class UserCreate(BaseModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=200)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: EmailStr
    display_name: str
    created_at: datetime


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------- Projects / threads / agents ----------
class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: Optional[str] = None
    github_repo: Optional[str] = None
    private: bool = True  # visibility of the auto-created GitHub repo (owner chooses per project)


class GithubStatus(BaseModel):
    connected: bool
    login: Optional[str] = None


class ProjectUpdate(BaseModel):
    """Partial update — only provided fields are changed."""
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    github_repo: Optional[str] = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    description: Optional[str] = None
    github_repo: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class ThreadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    kind: str
    agent_role: Optional[str] = None
    title: Optional[str] = None
    created_at: datetime


class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    role: str
    status: str
    status_changed_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    thread_id: UUID
    conversation_id: Optional[UUID] = None
    sender: str
    receiver: Optional[str] = None
    type: str
    content: str
    is_streaming: bool
    created_at: datetime


class CommitOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    message_id: Optional[UUID] = None
    sha: Optional[str] = None
    branch: str
    repo: str
    commit_message: str
    url: Optional[str] = None
    status: str
    created_at: datetime


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    actor: str
    action: str
    entity_type: str
    entity_id: Optional[UUID] = None
    created_at: datetime


# ---------- WebSocket envelope (mirrors docs/03-websocket-design.md §2) ----------
class WSEnvelope(BaseModel):
    type: str
    thread_id: Optional[str] = None
    payload: dict[str, Any] = Field(default_factory=dict)
    ts: Optional[str] = None
