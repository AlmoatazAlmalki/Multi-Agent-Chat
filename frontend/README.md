# Frontend — Step 4

Next.js (App Router, TypeScript) + Tailwind v4 chat UI for the multi-agent platform. Slack/Discord
style: projects sidebar, chat timeline with live streaming, right panel with agent-status pills,
routing visualization, and an activity log. **Holds no AI keys** — it only talks to the backend
(REST for management, one multiplexed WebSocket for realtime).

## Run

The backend must be up first (`docker compose up` at the repo root → API on `:8000`).

```bash
cd frontend
npm install          # first time
npm run dev          # http://localhost:3000  (or: next dev <dir> -p <port>)
```

Backend base URL defaults to `http://localhost:8000`; override with `NEXT_PUBLIC_API_BASE`.
The dev backend sets `CORS_ORIGINS=*` (bearer-token auth, no cookies), so any dev port works.

## Layout

```
app/
  page.tsx              auth gate: <Login> or <Workspace>, token persisted in localStorage
  layout.tsx, globals.css   dark theme (Tailwind v4)
  lib/   config · types · api (typed REST client) · theme (role/status colors)
  hooks/ useSocket      one WS, token via query param, Strict-Mode-safe, auto-reconnect
  components/ Login · Workspace (sidebar + chat + right panel)
```

## How realtime is handled

- **Streaming reassembly**: `stream.start` creates a bubble keyed by `message_id`, `stream.delta`
  appends, `stream.end` finalizes; the trailing `message.created` replaces it as authoritative.
- **Routing viz** reads `routing.update` (carries `conversation_id`) → shows `from → to`, `hop x/max`,
  and `active`/`halted`.
- **Agent status pills** update from `agent.status` (project-scoped).

## Verified in-browser (Step 4 gate)

Register → create project (auto-provisions threads) → send in the Main thread → the full chain
streamed **You → Manager → Planner → Architect → Coder → QA**, routing reached `hop 4/12`, Activity
logged "Conversation complete", and switching to an agent room was instant. Zero console errors.

> Not dockerized yet (Step 6). Run via the dev server for now.
