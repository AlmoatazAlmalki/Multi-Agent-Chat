"""SQLAlchemy models — THIN MAPPINGS over the canonical schema in db/init.sql.

Rules enforced here:
  * Never call Base.metadata.create_all(); init.sql is the single source of truth.
  * PG enums use create_type=False so SQLAlchemy never tries to re-CREATE TYPE.
  * The `messages.metadata` column is mapped to the attribute `meta` (SQLAlchemy reserves
    `metadata` on the declarative base).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ENUM as PGEnum
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import declarative_base

Base = declarative_base()


def _enum(*values: str, name: str) -> PGEnum:
    """A PG enum bound to an existing type (no CREATE TYPE emitted)."""
    return PGEnum(*values, name=name, create_type=False)


SENDER_ROLES = ("user", "manager", "planner", "architect", "coder", "qa", "system")
AGENT_ROLES = ("manager", "planner", "architect", "coder", "qa")
MESSAGE_TYPES = ("user_message", "agent_message", "system_message")
AGENT_STATUSES = ("idle", "thinking", "planning", "coding", "reviewing", "testing", "waiting", "error")
THREAD_KINDS = ("user_manager", "agent_room", "agent_to_agent")


def _uuid_pk() -> Column:
    return Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _created_at() -> Column:
    return Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )


class User(Base):
    __tablename__ = "users"

    id = _uuid_pk()
    email = Column(Text, nullable=False, unique=True)
    display_name = Column(Text, nullable=False)
    password_hash = Column(Text, nullable=False)
    created_at = _created_at()
    # Per-user GitHub connection (OAuth). Token is stored Fernet-encrypted (see app/crypto.py).
    github_login = Column(Text)
    github_token_enc = Column(Text)


class Project(Base):
    __tablename__ = "projects"

    id = _uuid_pk()
    owner_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name = Column(Text, nullable=False)
    description = Column(Text)
    github_repo = Column(Text)
    created_at = _created_at()
    updated_at = _created_at()


class ProjectMember(Base):
    __tablename__ = "project_members"

    project_id = Column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role = Column(Text, nullable=False, default="member")


class Agent(Base):
    __tablename__ = "agents"

    id = _uuid_pk()
    project_id = Column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    role = Column(_enum(*SENDER_ROLES, name="sender_role"), nullable=False)
    status = Column(_enum(*AGENT_STATUSES, name="agent_status"), nullable=False, default="idle")
    current_thread = Column(UUID(as_uuid=True))
    status_changed_at = _created_at()
    config = Column(JSONB, nullable=False, default=dict)


class Thread(Base):
    __tablename__ = "threads"

    id = _uuid_pk()
    project_id = Column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    kind = Column(_enum(*THREAD_KINDS, name="thread_kind"), nullable=False)
    agent_role = Column(_enum(*SENDER_ROLES, name="sender_role"))
    title = Column(Text)
    created_at = _created_at()


class Conversation(Base):
    __tablename__ = "conversations"

    id = _uuid_pk()
    project_id = Column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    origin_thread = Column(UUID(as_uuid=True), ForeignKey("threads.id", ondelete="CASCADE"), nullable=False)
    status = Column(_enum("active", "completed", "halted", name="conversation_status"), nullable=False, default="active")
    hop_count = Column(Integer, nullable=False, default=0)
    max_hops = Column(Integer, nullable=False, default=12)
    message_budget = Column(Integer, nullable=False, default=100)
    created_at = _created_at()
    closed_at = Column(DateTime(timezone=True))


class Message(Base):
    __tablename__ = "messages"

    id = _uuid_pk()
    project_id = Column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    thread_id = Column(UUID(as_uuid=True), ForeignKey("threads.id", ondelete="CASCADE"), nullable=False)
    conversation_id = Column(UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"))
    sender = Column(_enum(*SENDER_ROLES, name="sender_role"), nullable=False)
    receiver = Column(_enum(*SENDER_ROLES, name="sender_role"))
    sender_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"))
    type = Column(_enum(*MESSAGE_TYPES, name="message_type"), nullable=False)
    content = Column(Text, nullable=False, default="")
    parent_id = Column(UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL"))
    is_streaming = Column(Boolean, nullable=False, default=False)
    token_usage = Column(JSONB)
    meta = Column("metadata", JSONB, nullable=False, default=dict)  # 'metadata' is reserved -> attr `meta`
    created_at = _created_at()


class Job(Base):
    __tablename__ = "jobs"

    id = _uuid_pk()
    project_id = Column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    conversation_id = Column(UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"))
    thread_id = Column(UUID(as_uuid=True), ForeignKey("threads.id", ondelete="SET NULL"))
    agent_role = Column(_enum(*SENDER_ROLES, name="sender_role"), nullable=False)
    status = Column(_enum("queued", "running", "succeeded", "failed", "cancelled", name="job_status"), nullable=False, default="queued")
    payload = Column(JSONB, nullable=False, default=dict)
    result = Column(JSONB)
    error = Column(Text)
    attempts = Column(Integer, nullable=False, default=0)
    created_at = _created_at()
    started_at = Column(DateTime(timezone=True))
    finished_at = Column(DateTime(timezone=True))


class Commit(Base):
    __tablename__ = "commits"

    id = _uuid_pk()
    project_id = Column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    message_id = Column(UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL"))
    sha = Column(Text)
    branch = Column(Text, nullable=False, default="main")
    repo = Column(Text, nullable=False)
    commit_message = Column(Text, nullable=False)
    url = Column(Text)
    status = Column(_enum("pending", "committed", "pushed", "failed", name="commit_status"), nullable=False, default="pending")
    author = Column(Text)
    created_at = _created_at()


class EmailNotification(Base):
    __tablename__ = "email_notifications"

    id = _uuid_pk()
    project_id = Column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    trigger = Column(_enum("task_finished", "project_completed", "bug_detected", "github_push_succeeded", name="email_trigger"), nullable=False)
    recipient = Column(Text, nullable=False)
    subject = Column(Text, nullable=False)
    body = Column(Text, nullable=False)
    status = Column(_enum("queued", "sent", "failed", name="email_status"), nullable=False, default="queued")
    error = Column(Text)
    created_at = _created_at()
    sent_at = Column(DateTime(timezone=True))


class AuditLog(Base):
    __tablename__ = "audit_log"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    project_id = Column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"))
    actor = Column(_enum(*SENDER_ROLES, name="sender_role"), nullable=False)
    actor_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"))
    action = Column(String, nullable=False)
    entity_type = Column(String, nullable=False)
    entity_id = Column(UUID(as_uuid=True))
    payload = Column(JSONB, nullable=False, default=dict)
    created_at = _created_at()
