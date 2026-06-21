# Step 1 — Architecture

Private multi-agent AI platform with **full conversational capabilities**. This document covers the
system architecture, processes, and data flows only. Database schema → [02-database-schema.md](02-database-schema.md).
WebSocket protocol → [03-websocket-design.md](03-websocket-design.md).

> **Scope gate:** This is Step 1 of the delivery plan (architecture + schema + WS design). No application
> code, dependency manifests, or Docker assets are produced yet — those begin at Step 2 after approval.

---

## 1. What this system is

A real-time, chat-based system where conversation is the primary interface — not a one-shot task runner:

- A **user** chats with the system (routed through the **Manager** agent).
- A user can open **any single agent** (Planner / Architect / Coder / QA) and chat with it directly.
- Agents talk **to each other**, always relayed through the Manager.
- **Every** message — user, agent, agent-to-agent, system — is persisted and visible in the UI.

The five agent roles are fixed: **Manager** (orchestrator), **Planner**, **Architect**, **Coder**, **QA/Publisher**.

---

## 2. Components & processes

The system is split into independent processes so that long-running AI work never blocks real-time chat.

| Process | Responsibility |
|---|---|
| **Next.js frontend** | Chat UI (Slack/Discord style). Holds **no** AI provider keys. Talks REST for management + WS for chat. |
| **FastAPI REST server** | CRUD/management: projects, threads, message history, auth, commits, audit reads. |
| **WebSocket server** | Real-time fan-out: live messages, typing, agent status, streaming deltas, routing viz. Stateless re: AI. |
| **Orchestrator (Manager)** | Central router. Receives user input, decides target agent, relays agent↔agent, enforces loop limits, logs everything. Runs as a service consuming the queue. |
| **Agent workers** | Execute one agent turn (call an AI provider, stream tokens, run tools). Horizontally scalable. Hold the AI keys. |
| **PostgreSQL** | System of record for everything: messages, threads, agents, audit log, commits, jobs, emails. |
| **Redis** | (a) Job queue for agent execution; (b) **pub/sub bus** bridging workers → WS server. |
| **AI providers** | Claude (primary coder + QA), OpenAI (architect fallback), Gemini (planner fallback). Reached only from workers. |
| **External integrations** | GitHub (commit/push on QA approval) and SMTP/email (notifications). Invoked from workers/orchestrator. |

### Process topology

```
                                  ┌──────────────────────────┐
                                  │      Next.js Frontend     │  (no AI keys)
                                  │  chat UI · sidebar · logs │
                                  └─────┬───────────────┬─────┘
                          REST (mgmt)   │               │  WebSocket (realtime)
                                        ▼               ▼
                            ┌────────────────┐   ┌────────────────────┐
                            │  FastAPI REST  │   │  WebSocket Server  │
                            │   (CRUD/auth)  │   │  (fan-out only)    │
                            └───────┬────────┘   └─────┬────────▲─────┘
                                    │                  │ sub    │ publish
                                    ▼                  ▼        │
                            ┌───────────────────────────────────┴──────┐
                            │                  Redis                    │
                            │   queue: agent jobs   ·   pub/sub: events │
                            └───────▲─────────────────────────┬────────┘
                          enqueue   │                 consume  │
                                    │                          ▼
                            ┌───────┴────────┐        ┌──────────────────┐
                            │  Orchestrator  │◀──────▶│  Agent Workers   │──▶ Claude / OpenAI / Gemini
                            │   (Manager)    │  jobs  │ planner/arch/    │──▶ GitHub
                            └───────┬────────┘        │ coder/qa         │──▶ SMTP/email
                                    │                 └────────┬─────────┘
                                    └─────────── persist ──────┴──────────┐
                                                                          ▼
                                                                ┌──────────────────┐
                                                                │    PostgreSQL    │
                                                                └──────────────────┘
```

---

## 3. The load-bearing detail: Redis → WebSocket bridge

Agent turns run inside **worker processes**, but the user's socket lives on the **WebSocket server** — a
different process. A worker cannot write to that socket directly. The bridge is **Redis pub/sub**:

1. Worker streams a token from the AI provider.
2. Worker `PUBLISH`es a `stream.delta` event to channel `thread:{thread_id}`.
3. The WS server is `SUBSCRIBE`d to that channel and fans the event out to every socket currently
   subscribed to that thread.

The same path carries `message.created`, `agent.status`, `agent.typing`, `routing.update`, and
`commit.created`. **Every realtime event the user sees originates as a Redis publish**, which is what makes
streaming and live status work across process boundaries. Channels:

- `thread:{thread_id}` — events scoped to one chat thread (messages, deltas, typing).
- `project:{project_id}` — project-wide events (agent status, routing viz, commits).

Before (or concurrent with) publishing, the producing process **persists** the event to Postgres, so the
DB is the source of truth and a client that reconnects can rebuild state from history (no event is
delivered solely via the ephemeral bus).

---

## 4. Core data flows

### 4.1 User → Manager → agent (a routed turn)

```
User types in a thread
  │ WS: message.send
  ▼
WS server  ──persist user message (Postgres)──▶  enqueue routing job (Redis)
  │
  └─ publish message.created on thread:{id}  ──▶ all subscribers see their own message echoed

Orchestrator consumes the routing job
  │ decides target agent (intent + thread context)
  │ opens/continues a CONVERSATION (loop-prevention envelope, §5)
  │ persist routing decision + audit entry
  │ publish routing.update on project:{id}      ──▶ routing visualization
  ▼ enqueue agent job for target agent

Agent worker consumes the agent job
  │ publish agent.status = thinking            ──▶ status pill updates
  │ call AI provider (streaming)
  │ publish stream.start / stream.delta*…      ──▶ tokens appear live
  │ persist final assistant message
  │ publish stream.end + message.created       ──▶ message finalized in timeline
  │ publish agent.status = idle
  └─ if agent addresses another agent → return control to Orchestrator (next hop)
```

### 4.2 Agent → agent (relayed)

Agents never message each other directly. An agent's turn can produce a message whose `receiver` is
another agent role; the worker hands that back to the **Orchestrator**, which validates the loop budget,
persists, publishes `routing.update`, and enqueues the next agent job. Typical chain:
`Planner → Architect → Coder → QA`.

### 4.3 QA approval → GitHub → chat

```
QA worker approves
  ▼ enqueue github job
GitHub worker: commit + push (token from secret store)
  ▼ persist row in commits, linked to the approving message
  │ publish commit.created on project:{id}      ──▶ commit card appears in chat / right panel
  └─ enqueue email job (push successful)
```

### 4.4 Email notifications

Triggered on: agent finishes task, project completed, bug detected, GitHub push successful. The
orchestrator/worker writes an `email_notifications` row (status `queued`), an email worker sends via SMTP
and flips status to `sent`/`failed`. The queue row makes delivery auditable and retryable.

---

## 5. Loop prevention (a real mechanism, not prose)

The Manager must prevent infinite agent↔agent loops. This is enforced with **concrete fields**, not
heuristics. Every routed exchange belongs to a **conversation** (a routing session) — see the
`conversations` table:

- `hop_count` — incremented by the Orchestrator on **every** agent-to-agent handoff.
- `max_hops` — hard ceiling (default e.g. 12). When `hop_count >= max_hops`, the Orchestrator **halts**
  the chain, writes a `system_message` ("routing budget exhausted"), sets the conversation `status =
  halted`, and emits an audit entry. No further agent jobs are enqueued for that conversation.
- `message_budget` — optional secondary ceiling on total messages within the conversation.
- Cycle guard: the Orchestrator also rejects a handoff that would re-enter a `(sender, receiver)` pair
  already seen in the current conversation beyond a small repeat threshold.

Because the counters live in the DB and are checked by the single Orchestrator before each enqueue, the
limit holds regardless of how many workers are running.

---

## 6. Threads / rooms model

"Each agent has its own chat thread" + "switch agents instantly" ⇒ a **threads** model, not a flat message
table. A project owns multiple threads (see `threads.kind`):

- `user_manager` — the user's main conversation (routed through the Manager).
- `agent_room` — one per agent role (Planner / Architect / Coder / QA) for direct user↔agent chat.
- `agent_to_agent` — relayed inter-agent exchanges, visible read-only in the UI.

Switching agents = subscribing to a different `thread_id` over the existing socket; history loads via REST.

---

## 7. Security & secrets (critical rules)

- **No AI provider keys in the frontend or in the browser, ever.** Keys live only in worker/orchestrator
  process environments, injected via environment variables / secret store.
- **WebSocket auth on the handshake.** A short-lived JWT (issued by the REST server at login) is presented
  on WS connect; the WS server validates it, binds `user_id` to the connection, and authorizes
  `thread.subscribe` / `message.send` against project membership. Unauthenticated sockets are closed.
- **All secrets via environment variables** — provider keys, GitHub token, SMTP credentials, DB/Redis URLs.
- **Everything is traceable.** The `audit_log` table records actor, action, entity, and payload for every
  state change (routing decision, message persisted, status change, commit, email, interrupt). This is a
  Step-1 design requirement, not a later add-on.

---

## 8. Where the spec's later steps attach (Step-1 readiness check)

The schema and protocol are designed now so later steps slot in without redesign:

| Later requirement | Already accommodated in Step 1 |
|---|---|
| Agent status (thinking/coding/reviewing) | `agents.status` enum + `agent.status` WS event |
| GitHub commits in chat | `commits` table linked to `messages`; `commit.created` event |
| Loop prevention | `conversations.hop_count` / `max_hops` enforced by Orchestrator (§5) |
| Audit / traceability | `audit_log` table (§7) |
| Email notifications | `email_notifications` queue table (§4.4) |
| Streaming responses | Redis pub/sub bridge + `stream.*` events (§3) |
| Multiple threads / instant switch | `threads.kind` model (§6) |
| Manager interrupt/redirect | `agent.interrupt` client event → Orchestrator (see WS doc) |

---

## 9. Explicitly out of scope for Step 1

- No `package.json` / `requirements.txt` / `Dockerfile` / compose files.
- No application code (frontend or backend).
- Concrete AI model IDs are deferred — Step 1 refers to providers by **role** (primary coder, architect
  fallback, planner fallback). Exact model strings will be pulled from the `claude-api` reference at the
  step that needs them, not guessed now.

**End of Step 1 architecture. Next: review & approval, then Step 2 (backend implementation).**
