# Step 6 — Deployment

How to run the whole platform (Postgres + Redis + API + WebSocket + worker + Next.js frontend) and
how to harden it for production. Architecture → [01-architecture.md](01-architecture.md).

## Components (recap)

| Service | Image / build | Port | Notes |
|---|---|---|---|
| `postgres` | postgres:16 | 5432 | runs `backend/db/init.sql` on first boot |
| `redis` | redis:7 | 6379 | job queue + pub/sub bridge |
| `api` | `./backend` | 8000 | REST + WebSocket (`/ws`); **no AI keys** |
| `worker` | `./backend` | — | agent execution; **the only process with AI/GitHub/SMTP keys** |
| `frontend` | `./frontend` | 3000 | Next.js (standalone); holds **no** secrets |

## Key model

Keys are **operator/shared** — one set in the root `.env`, used by all users (you pay for usage).
They live only in the `worker` process and are **never** sent to the browser. See
[01-architecture.md](01-architecture.md) §7. The frontend talks only to the backend.

---

## Quick start (local, full stack in Docker)

```bash
git clone https://github.com/AlmoatazAlmalki/Multi-Agent
cd Multi-Agent
cp .env.example .env          # fill in your keys (see below); empty => stub/recorded mode
docker compose up -d --build  # postgres, redis, api, worker, frontend
```

- Frontend: http://localhost:3000
- API docs: http://localhost:8000/docs
- Stop: `docker compose down` (add `-v` to also wipe the database).

> The frontend bakes `NEXT_PUBLIC_API_BASE` at **build** time (the browser uses it to reach the API).
> It defaults to `http://localhost:8000`. For a real host, set it before building:
> `NEXT_PUBLIC_API_BASE=https://api.yourdomain.com docker compose build frontend`.

### Development alternative

For fast iteration, run the backend in Docker and the frontend with the dev server:
`docker compose up -d --build api worker` then `cd frontend && npm install && npm run dev`.

## Configuration (root `.env`)

| Var | Purpose |
|---|---|
| `CLAUDE_API_KEY` | Claude — primary coder/QA/manager/planner. Empty ⇒ deterministic stub. |
| `OPENAI_API_KEY` / `OPENAI_MODEL` | OpenAI — the Architect. Set `OPENAI_MODEL` to a model your project can access. |
| `AGENT_MODEL` | Claude model id (default `claude-opus-4-8`). |
| `MAX_HOPS` | Loop-prevention ceiling. **Cost lever**: a full chain = 5 model calls per message. |
| `GITHUB_TOKEN` / `GITHUB_DEFAULT_REPO` | Real commit push on QA approval. Empty ⇒ recorded only. |
| `SMTP_*` | Email send (e.g. Resend: host `smtp.resend.com`, user `resend`, pass = API key, from = verified sender). Empty ⇒ queued only. |

---

## Production hardening

The default compose is dev-friendly. Before exposing it publicly, do **all** of the following:

1. **Pin CORS.** The dev API runs `CORS_ORIGINS=*`. Set it to your exact frontend origin and rebuild
   the `api`:
   ```yaml
   # docker-compose.yml → api.environment
   CORS_ORIGINS: https://app.yourdomain.com
   ```
2. **Strong `JWT_SECRET`.** Replace the placeholder with a long random value (`openssl rand -hex 32`).
3. **Change DB credentials** (`postgres` user/password + the `DATABASE_URL` in api/worker) and
   **don't publish** the `5432`/`6379` ports — drop the `ports:` on `postgres`/`redis` so only the
   internal Docker network reaches them.
4. **Terminate TLS** at a reverse proxy (Caddy/Nginx/Traefik) in front of `frontend` (3000) and `api`
   (8000); use `wss://` for the WebSocket. Point `NEXT_PUBLIC_API_BASE` at the public HTTPS API URL.
5. **Rotate keys** that were ever shared, and keep `.env` out of git (already in `.gitignore`).
6. **Access control.** Registration is currently open and there are no per-user usage limits — for a
   public deployment add invite-only signup + quotas before sharing your keys with the world.

## Scaling

- **Workers** are stateless and pull from the Redis queue — scale them horizontally:
  `docker compose up -d --scale worker=3`.
- The **WS server** is also horizontally scalable: each instance runs its own Redis subscriber and
  fans out to its local sockets, so any instance can serve any client (put them behind a sticky LB).

## Verify a deployment

```bash
curl localhost:8000/health
python backend/scripts/e2e_smoke.py    # REST + WS streaming round-trip
python backend/scripts/e2e_step3.py    # agent chain + loop guard
python backend/scripts/e2e_step5.py    # commit + email triggers
# with real keys configured:
python backend/scripts/verify_live.py  # real Claude/OpenAI responses
```

## Not yet included (roadmap)

- Frontend has no per-route auth middleware (the app gates on the stored token client-side).
- **Step 3b**: the Coder writing real files via tool-use (then GitHub pushes real code, not a summary).
- Per-user keys (BYOK) / usage metering — see the key-model discussion in the project notes.
