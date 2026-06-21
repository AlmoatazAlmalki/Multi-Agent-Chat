# Step 2 — Database Schema (PostgreSQL)

Concrete DDL for the multi-agent chat platform. This is part of **Step 1 of the delivery plan** (design
only) — the SQL here is the design artifact, not a migration to run yet. Architecture context →
[01-architecture.md](01-architecture.md). Events that read/write these tables → [03-websocket-design.md](03-websocket-design.md).

Design notes:
- UUID primary keys (`gen_random_uuid()` from `pgcrypto`) so IDs can be minted client-/worker-side.
- `created_at` / `updated_at` as `timestamptz` (UTC). The spec's `timestamp` field maps to `created_at`.
- The spec's **exact** `Message` enums are honored, then extended (see `sender_role`, `message_type`).
- Enforced via real columns, not prose: loop budget (`conversations`), audit (`audit_log`), agent status.

```sql
-- ============================================================
-- Extensions & enums
-- ============================================================
CREATE EXTENSION IF NOT EXISTS pgcrypto;     -- gen_random_uuid()

-- Spec-exact sender set, plus 'system' for system_message authoring.
CREATE TYPE sender_role AS ENUM (
    'user', 'manager', 'planner', 'architect', 'coder', 'qa', 'system'
);

-- Spec-exact message types.
CREATE TYPE message_type AS ENUM (
    'user_message', 'agent_message', 'system_message'
);

-- Agent live status (spec: thinking / coding / reviewing) + lifecycle states.
CREATE TYPE agent_status AS ENUM (
    'idle', 'thinking', 'planning', 'coding', 'reviewing', 'testing', 'waiting', 'error'
);

CREATE TYPE thread_kind AS ENUM (
    'user_manager',     -- user's main conversation, routed via Manager
    'agent_room',       -- direct user <-> single agent
    'agent_to_agent'    -- relayed inter-agent exchange (read-only in UI)
);

CREATE TYPE conversation_status AS ENUM (
    'active', 'completed', 'halted'   -- 'halted' = loop budget exhausted / aborted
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
-- Identity (needed for WS handshake auth; keys never leave backend)
-- ============================================================
CREATE TABLE users (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email         TEXT NOT NULL UNIQUE,
    display_name  TEXT NOT NULL,
    password_hash TEXT NOT NULL,                 -- argon2/bcrypt; never plaintext
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ============================================================
-- Projects (left sidebar)
-- ============================================================
CREATE TABLE projects (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id    UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    description TEXT,
    github_repo TEXT,                            -- e.g. "owner/repo"; nullable until linked
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Project membership = WS authorization boundary for subscribe/send.
CREATE TABLE project_members (
    project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id    UUID NOT NULL REFERENCES users(id)    ON DELETE CASCADE,
    role       TEXT NOT NULL DEFAULT 'member',       -- owner | member
    PRIMARY KEY (project_id, user_id)
);

-- ============================================================
-- Agents (one row per role per project, carries live status)
-- ============================================================
CREATE TABLE agents (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    role            sender_role NOT NULL,            -- manager|planner|architect|coder|qa
    status          agent_status NOT NULL DEFAULT 'idle',
    current_thread  UUID,                            -- thread the agent is acting in (nullable)
    status_changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    config          JSONB NOT NULL DEFAULT '{}'::jsonb,  -- provider/model role mapping, etc.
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
    agent_role  sender_role,                         -- set for agent_room (which agent); else NULL
    title       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- exactly one user_manager thread per project; one agent_room per agent role
    CONSTRAINT agent_room_has_role
        CHECK ((kind = 'agent_room') = (agent_role IS NOT NULL))
);
CREATE UNIQUE INDEX one_user_manager_per_project
    ON threads (project_id) WHERE kind = 'user_manager';
CREATE UNIQUE INDEX one_room_per_agent
    ON threads (project_id, agent_role) WHERE kind = 'agent_room';

-- ============================================================
-- Conversations (routing sessions — the loop-prevention envelope)
-- ============================================================
CREATE TABLE conversations (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id     UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    origin_thread  UUID NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    status         conversation_status NOT NULL DEFAULT 'active',
    hop_count      INT  NOT NULL DEFAULT 0,          -- incremented per agent->agent handoff
    max_hops       INT  NOT NULL DEFAULT 12,         -- hard ceiling enforced by Orchestrator
    message_budget INT  NOT NULL DEFAULT 100,        -- secondary ceiling on total messages
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at      TIMESTAMPTZ,
    CHECK (hop_count >= 0 AND hop_count <= max_hops)
);

-- ============================================================
-- Messages (the core; spec fields honored + extended)
-- ============================================================
CREATE TABLE messages (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,    -- spec: project_id
    thread_id       UUID NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    conversation_id UUID REFERENCES conversations(id) ON DELETE SET NULL,        -- routing session
    sender          sender_role NOT NULL,                                        -- spec: sender
    receiver        sender_role,                                                 -- spec: receiver (NULL = broadcast/thread)
    sender_user_id  UUID REFERENCES users(id),                                   -- set when sender='user'
    type            message_type NOT NULL,                                       -- spec: type
    content         TEXT NOT NULL DEFAULT '',                                    -- spec: content
    parent_id       UUID REFERENCES messages(id) ON DELETE SET NULL,             -- reply/handoff link
    is_streaming    BOOLEAN NOT NULL DEFAULT false,                              -- true while tokens stream
    token_usage     JSONB,                                                       -- {prompt, completion} when known
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()                           -- spec: timestamp
);
CREATE INDEX messages_thread_created   ON messages (thread_id, created_at);
CREATE INDEX messages_project_created  ON messages (project_id, created_at);
CREATE INDEX messages_conversation     ON messages (conversation_id);

-- ============================================================
-- Jobs (persistence behind the Redis agent-execution queue)
-- ============================================================
CREATE TABLE jobs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    conversation_id UUID REFERENCES conversations(id) ON DELETE SET NULL,
    thread_id       UUID REFERENCES threads(id) ON DELETE SET NULL,
    agent_role      sender_role NOT NULL,                  -- which agent (or 'manager' for routing)
    status          job_status NOT NULL DEFAULT 'queued',
    payload         JSONB NOT NULL DEFAULT '{}'::jsonb,    -- inputs (prompt context refs, etc.)
    result          JSONB,                                 -- output summary
    error           TEXT,
    attempts        INT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at      TIMESTAMPTZ,
    finished_at     TIMESTAMPTZ
);
CREATE INDEX jobs_status ON jobs (status, created_at);

-- ============================================================
-- GitHub commits (surfaced in chat; linked to the approving message)
-- ============================================================
CREATE TABLE commits (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    message_id   UUID REFERENCES messages(id) ON DELETE SET NULL,   -- chat linkage (QA approval msg)
    sha          TEXT,
    branch       TEXT NOT NULL DEFAULT 'main',
    repo         TEXT NOT NULL,                                     -- "owner/repo"
    commit_message TEXT NOT NULL,
    url          TEXT,                                              -- html_url once pushed
    status       commit_status NOT NULL DEFAULT 'pending',
    author       TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX commits_project ON commits (project_id, created_at);

-- ============================================================
-- Email notifications (queued + auditable; SMTP creds stay backend)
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
-- Audit log (everything traceable — critical rule)
-- ============================================================
CREATE TABLE audit_log (
    id          BIGSERIAL PRIMARY KEY,
    project_id  UUID REFERENCES projects(id) ON DELETE SET NULL,
    actor       sender_role NOT NULL,            -- who caused it (user/manager/agent/system)
    actor_user_id UUID REFERENCES users(id),     -- set when a human actor
    action      TEXT NOT NULL,                   -- e.g. 'route.decide','message.persist',
                                                 --      'agent.status','commit.push','email.send',
                                                 --      'conversation.halt','agent.interrupt'
    entity_type TEXT NOT NULL,                   -- 'message' | 'conversation' | 'commit' | ...
    entity_id   UUID,
    payload     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX audit_project_created ON audit_log (project_id, created_at);
CREATE INDEX audit_action          ON audit_log (action);
```

## Relationship summary

```
users ─< project_members >─ projects ─< threads ─< messages >─ conversations
                              │  │           │
                              │  ├─< agents  └─(agent_room → agent_role)
                              │  ├─< jobs
                              │  ├─< commits >── messages (linkage)
                              │  ├─< email_notifications
                              │  └─< audit_log
```

## How each spec / later-step need maps to a column

| Requirement | Table.column |
|---|---|
| Message: id, project_id, sender, receiver, content, timestamp, type | `messages.{id, project_id, sender, receiver, content, created_at, type}` |
| Agent status thinking/coding/reviewing | `agents.status` (enum `agent_status`) |
| Loop prevention | `conversations.{hop_count, max_hops, message_budget, status}` |
| Multiple threads / instant switch | `threads.kind` + per-agent `agent_room` |
| GitHub commit in chat | `commits` ↔ `messages.id` |
| Email on events | `email_notifications.trigger` + `status` |
| Full traceability / audit | `audit_log` |
| Streaming | `messages.is_streaming` (+ pub/sub events, no schema needed) |
| Agent execution jobs (Redis) | `jobs` (durable mirror of the queue) |

**End of schema design. No migration is executed in Step 1 — this DDL is reviewed, then applied in Step 2.**
