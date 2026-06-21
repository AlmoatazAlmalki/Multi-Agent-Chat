# Multi-Agent AI Platform

A private, real-time **chat-based** multi-agent system: users chat with the system, chat with each agent
directly, and watch agents collaborate — with every message persisted, traceable, and visible in the UI.

Agent roles: **Manager** (orchestrator) · **Planner** · **Architect** · **Coder** · **QA/Publisher**.

## Status — all 6 steps built ✅

Full stack runs with `docker compose up --build` (frontend, API/WS, worker, Postgres, Redis). With
operator AI keys configured, agents respond for real; without keys it runs in a deterministic stub
mode. Deployment + hardening → [docs/04-deployment.md](docs/04-deployment.md).

| Step | Scope | State |
|---|---|---|
| **1** | Architecture + DB schema + WebSocket design | ✅ approved |
| **2** | Backend implementation (FastAPI, REST, WS server, models) | ✅ built — see [backend/README.md](backend/README.md) |
| **3** | Agent system + orchestrator (Manager, workers, loop control) | ✅ built — Claude provider + keyless stub, agent↔agent routing, hop_count loop guard |
| **4** | Frontend chat UI (Next.js, Tailwind, live streaming) | ✅ built — see [frontend/](frontend/), verified in-browser |
| **5** | GitHub + Email integration | ✅ built — QA-approval → commit + email triggers, graceful degradation |
| **6** | Deployment guide | ✅ built — full-stack compose (frontend dockerized) + [docs/04-deployment.md](docs/04-deployment.md) |

## Design documents

- [docs/01-architecture.md](docs/01-architecture.md) — components, processes, data flows, the Redis→WS
  bridge, loop prevention, security.
- [docs/02-database-schema.md](docs/02-database-schema.md) — full PostgreSQL DDL (messages, threads,
  conversations, agents, jobs, commits, emails, audit log).
- [docs/03-websocket-design.md](docs/03-websocket-design.md) — event envelope, client/server events,
  pub/sub channel mapping, streaming lifecycle.

## Tech stack (target)

Frontend: Next.js (TypeScript) · Tailwind · WebSockets.
Backend: FastAPI (Python) · WebSocket server · REST.
Data: PostgreSQL · Redis (queue + pub/sub).
AI providers (by role, abstract for now): Claude (primary coder + QA), OpenAI (architect fallback),
Gemini (planner fallback). **Provider keys live only in backend workers — never in the frontend.**

---

> **Next action:** review the three design documents above. On approval, proceed to **Step 2 — backend
> implementation**.
