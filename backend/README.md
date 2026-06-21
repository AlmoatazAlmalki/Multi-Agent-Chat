# Backend — Step 2

FastAPI REST + WebSocket server, PostgreSQL persistence, and the Redis pub/sub bridge that carries
realtime/streaming events. Includes a **placeholder "echo" worker** so the full pipeline round-trips
end-to-end; real AI agents + orchestrator routing arrive in **Step 3**.

## Layout

```
backend/
  app/
    config.py          env-driven settings (pydantic-settings)
    db.py              async SQLAlchemy engine/session
    redis_client.py    Redis client + publish/enqueue helpers
    security.py        PBKDF2 password hashing + JWT (PyJWT, HS256)
    models.py          thin SQLAlchemy mappings over db/init.sql (never create_all)
    schemas.py         pydantic request/response + WS envelope
    serializers.py     JSON-safe payloads for WS/Redis
    events.py          WS event envelope + event-type constants
    deps.py            auth + project-membership dependencies
    routers/           auth, projects, threads, agents, commits, audit
    ws/                manager (fan-out) · subscriber (Redis->WS bridge) · endpoint (/ws)
    orchestrator/      routing primitives (Step-3 stub)
    worker.py          echo worker (Step-3 placeholder) — `python -m app.worker`
  db/init.sql          canonical schema (source of truth)
  Dockerfile           python:3.12-slim
```

## Step 3 — agents + orchestrator

The echo worker is replaced by real provider-backed agents and a routed chain:

- **Providers** (`app/agents/providers.py`): Claude is the real primary provider (streams via the
  Anthropic SDK, `claude-opus-4-8`, adaptive thinking). OpenAI/Gemini are declared but **not
  implemented** (they report `available=False` and are skipped). With **no key**, every role resolves
  to a deterministic **stub** — which still exercises the full pipeline.
- **System prompts** per role in `app/agents/prompts.py` (manager/planner/architect/coder/qa).
- **Orchestrator** (`app/orchestrator/manager.py`): a message in the `user_manager` thread starts a
  routed chain `manager → planner → architect → coder → qa`. Each handoff increments
  `conversations.hop_count`; the chain **halts before exceeding `max_hops`** (the schema CHECK), writing
  a "routing budget exhausted" system message and `status='halted'`. QA terminates a clean run.
- `agent_room` threads remain single direct turns with that agent.

**Enable real Claude:** set `CLAUDE_API_KEY` in the worker/api env (e.g. in `docker-compose.yml` or
`.env`) and rebuild. Keep `MAX_HOPS` modest — each hop is a real model call. **Not yet implemented
(Step 3b):** the Coder writing real files via tool-use.

Verify: `python backend/scripts/e2e_step3.py` (keyless) drives the chain, asserts `hop_count` climbs,
the loop guard halts at the budget, and a full chain completes.

## Step 5 — GitHub + Email

When the QA agent ends a chain, the Manager reads its verdict (`app/agents/verdict.py`, anchored on
`Verdict: APPROVE|REJECT`) and fires integrations from `advance_chain`'s **complete** branch only
(never on a halt):

- **APPROVE** → `integrations/github.record_commit`: inserts a `commits` row, surfaces it in chat +
  a `commit.created` event, and emails `github_push_succeeded` + `project_completed`.
- **REJECT** → emails `bug_detected`, **no commit**.

**Graceful degradation (the verifiable path):** with no `GITHUB_TOKEN`/repo the commit is *recorded*
(`status='committed'`, not `pushed`); with no SMTP the email row is *recorded* (`status='queued'`).
Set `GITHUB_TOKEN` + a project `github_repo` to push a run-summary file via the GitHub contents API;
set `SMTP_*` to actually send. Secrets are worker/orchestrator env only — never sent to the frontend.

Verify: `python backend/scripts/e2e_step5.py` (approve → 1 `committed` commit + chat note; reject → 0
commits), then check emails via psql:
`SELECT trigger, status, count(*) FROM email_notifications WHERE project_id='<id>' GROUP BY 1,2;`

## Run (Docker — recommended)

From the repo root (`C:\multi-agent-platform`):

```bash
docker compose up --build
```

Brings up Postgres (runs `db/init.sql` on first boot), Redis, the API (`:8000`), and the worker.

- Health: http://localhost:8000/health
- API docs: http://localhost:8000/docs
- After editing `db/init.sql`: `docker compose down -v && docker compose up --build` (init runs only on an empty volume).

## Smoke test (curl)

```bash
# 1) register -> returns a JWT
curl -s -X POST localhost:8000/auth/register -H "content-type: application/json" \
  -d '{"email":"me@example.com","display_name":"Me","password":"password123"}'
# 2) create a project (provisions 5 agents + 5 threads)
curl -s -X POST localhost:8000/projects -H "authorization: Bearer <TOKEN>" \
  -H "content-type: application/json" -d '{"name":"First project"}'
# 3) list threads, then connect a WS client to ws://localhost:8000/ws?token=<TOKEN>,
#    send {"type":"thread.subscribe","payload":{"thread_id":"<id>"}} then
#    {"type":"message.send","payload":{"thread_id":"<id>","content":"hello"}}
#    -> you receive message.created, then stream.start/delta*/end from the echo worker.
```

## Local (no Docker)

Requires PostgreSQL + Redis running locally. Then:

```bash
python -m venv .venv && .venv/Scripts/activate    # Windows
pip install -r requirements.txt
psql "$DATABASE_URL" -f db/init.sql               # apply schema once
cp .env.example .env                              # adjust DATABASE_URL / REDIS_URL
uvicorn app.main:app --reload                     # API + WS
python -m app.worker                              # in a second terminal
```

## Verification status (this build)

Static checks (Python 3.14 / Windows):
- ✅ all 25 modules byte-compile
- ✅ full import graph (`app.main` + `app.worker`) imports cleanly
- ✅ all 12 REST endpoints + `/ws` registered (via OpenAPI schema)
- ✅ SQLAlchemy mappers configure; representative queries compile against the PG dialect; 11 tables

Live end-to-end (Docker stack up — `scripts/e2e_smoke.py`):
- ✅ register → JWT → create project auto-provisions 5 agents + 5 threads
- ✅ WebSocket handshake auth, subscribe, `thread.history`
- ✅ `message.send` → user echo → `agent.status` → `stream.start` / 11×`stream.delta` / `stream.end`
  → final `message.created` (the Redis→WS streaming bridge)
- ✅ persistence: messages (`user`,`coder`) + audit rows (`project.create`,`message.send`,`message.persist`)

Reproduce: `docker compose up --build` then `python backend/scripts/e2e_smoke.py`.

> Notes: redis-py 8's async blocking pops impose an internal ~5s read deadline, so the worker polls
> with `RPOP` (same FIFO queue). A local `.venv/` here is for the static/e2e scripts — excluded from
> the Docker build (`.dockerignore`), safe to delete.
