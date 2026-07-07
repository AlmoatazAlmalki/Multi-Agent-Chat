-- Canonical schema for the multi-agent platform (source of truth).
-- Mounted into Postgres at /docker-entrypoint-initdb.d/init.sql and run once on an EMPTY volume.
-- NOTE: to re-apply after edits, recreate the volume: `docker compose down -v && docker compose up`.
-- SQLAlchemy models in app/models.py are THIN MAPPINGS over these tables; never create_all().

-- ============================================================
-- Extensions & enums
-- ============================================================
CREATE EXTENSION IF NOT EXISTS pgcrypto;     -- gen_random_uuid()

CREATE TYPE sender_role AS ENUM (
    'user', 'manager', 'planner', 'architect', 'coder', 'qa', 'system'
);

CREATE TYPE message_type AS ENUM (
    'user_message', 'agent_message', 'system_message'
);

CREATE TYPE agent_status AS ENUM (
    'idle', 'thinking', 'planning', 'coding', 'reviewing', 'testing', 'waiting', 'error'
);

CREATE TYPE thread_kind AS ENUM (
    'user_manager', 'agent_room', 'agent_to_agent'
);

CREATE TYPE conversation_status AS ENUM (
    'active', 'completed', 'halted'
);

CREATE TYPE job_status AS ENUM (
    'queued', 'running', 'succeeded', 'failed', 'cancelled'
);

CREATE TYPE commit_status AS ENUM (
    'pending', 'committed', 'pushed', 'failed'
);

CREATE TYPE email_status AS ENUM (
    'queued', 'sent', 'failed'
);

CREATE TYPE email_trigger AS ENUM (
    'task_finished', 'project_completed', 'bug_detected', 'github_push_succeeded'
);

-- ============================================================
-- Identity
-- ============================================================
CREATE TABLE users (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email            TEXT NOT NULL UNIQUE,
    display_name     TEXT NOT NULL,
    password_hash    TEXT NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    github_login     TEXT,          -- the connected GitHub username (per-user OAuth)
    github_token_enc TEXT           -- Fernet-encrypted OAuth access token; NULL => not connected
);

-- ============================================================
-- Projects
-- ============================================================
CREATE TABLE projects (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id    UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    description TEXT,
    github_repo TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE project_members (
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id    UUID NOT NULL REFERENCES users(id)    ON DELETE CASCADE,
    role       TEXT NOT NULL DEFAULT 'member',
    PRIMARY KEY (project_id, user_id)
);

-- ============================================================
-- Agents (one row per role per project)
-- ============================================================
CREATE TABLE agents (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id        UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    role              sender_role NOT NULL,
    status            agent_status NOT NULL DEFAULT 'idle',
    current_thread    UUID,
    status_changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    config            JSONB NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (project_id, role),
    CHECK (role <> 'user' AND role <> 'system')
);

-- ============================================================
-- Threads / rooms
-- ============================================================
CREATE TABLE threads (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id  UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind        thread_kind NOT NULL,
    agent_role  sender_role,
    title       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT agent_room_has_role
        CHECK ((kind = 'agent_room') = (agent_role IS NOT NULL))
);
CREATE UNIQUE INDEX one_user_manager_per_project
    ON threads (project_id) WHERE kind = 'user_manager';
CREATE UNIQUE INDEX one_room_per_agent
    ON threads (project_id, agent_role) WHERE kind = 'agent_room';

-- ============================================================
-- Conversations (loop-prevention envelope)
-- ============================================================
CREATE TABLE conversations (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id     UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    origin_thread  UUID NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    status         conversation_status NOT NULL DEFAULT 'active',
    hop_count      INT  NOT NULL DEFAULT 0,
    max_hops       INT  NOT NULL DEFAULT 12,
    message_budget INT  NOT NULL DEFAULT 100,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at      TIMESTAMPTZ,
    CHECK (hop_count >= 0 AND hop_count <= max_hops)
);

-- ============================================================
-- Messages
-- ============================================================
CREATE TABLE messages (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    thread_id       UUID NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    conversation_id UUID REFERENCES conversations(id) ON DELETE SET NULL,
    sender          sender_role NOT NULL,
    receiver        sender_role,
    sender_user_id  UUID REFERENCES users(id),
    type            message_type NOT NULL,
    content         TEXT NOT NULL DEFAULT '',
    parent_id       UUID REFERENCES messages(id) ON DELETE SET NULL,
    is_streaming    BOOLEAN NOT NULL DEFAULT false,
    token_usage     JSONB,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX messages_thread_created  ON messages (thread_id, created_at);
CREATE INDEX messages_project_created ON messages (project_id, created_at);
CREATE INDEX messages_conversation    ON messages (conversation_id);

-- ============================================================
-- Jobs (durable mirror of the Redis agent-execution queue)
-- ============================================================
CREATE TABLE jobs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    conversation_id UUID REFERENCES conversations(id) ON DELETE SET NULL,
    thread_id       UUID REFERENCES threads(id) ON DELETE SET NULL,
    agent_role      sender_role NOT NULL,
    status          job_status NOT NULL DEFAULT 'queued',
    payload         JSONB NOT NULL DEFAULT '{}'::jsonb,
    result          JSONB,
    error           TEXT,
    attempts        INT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at      TIMESTAMPTZ,
    finished_at     TIMESTAMPTZ
);
CREATE INDEX jobs_status ON jobs (status, created_at);

-- ============================================================
-- GitHub commits (surfaced in chat)
-- ============================================================
CREATE TABLE commits (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id     UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    message_id     UUID REFERENCES messages(id) ON DELETE SET NULL,
    sha            TEXT,
    branch         TEXT NOT NULL DEFAULT 'main',
    repo           TEXT NOT NULL,
    commit_message TEXT NOT NULL,
    url            TEXT,
    status         commit_status NOT NULL DEFAULT 'pending',
    author         TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX commits_project ON commits (project_id, created_at);

-- ============================================================
-- Email notifications
-- ============================================================
CREATE TABLE email_notifications (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id  UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    trigger     email_trigger NOT NULL,
    recipient   TEXT NOT NULL,
    subject     TEXT NOT NULL,
    body        TEXT NOT NULL,
    status      email_status NOT NULL DEFAULT 'queued',
    error       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    sent_at     TIMESTAMPTZ
);
CREATE INDEX email_status_idx ON email_notifications (status, created_at);

-- ============================================================
-- Audit log (everything traceable)
-- ============================================================
CREATE TABLE audit_log (
    id            BIGSERIAL PRIMARY KEY,
    project_id    UUID REFERENCES projects(id) ON DELETE SET NULL,
    actor         sender_role NOT NULL,
    actor_user_id UUID REFERENCES users(id),
    action        TEXT NOT NULL,
    entity_type   TEXT NOT NULL,
    entity_id     UUID,
    payload       JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX audit_project_created ON audit_log (project_id, created_at);
CREATE INDEX audit_action          ON audit_log (action);
