# Step 3 — WebSocket Design

Real-time protocol for the multi-agent chat platform. Part of **Step 1 of the delivery plan** (design only).
Architecture context → [01-architecture.md](01-architecture.md). Tables referenced → [02-database-schema.md](02-database-schema.md).

The WebSocket server does **fan-out only**: it owns no AI logic and holds no provider keys. Every realtime
event it sends to clients arrives via Redis pub/sub from the orchestrator or a worker (see Architecture §3).

---

## 1. Connection & authentication

- **Endpoint:** `wss://<host>/ws`
- **Auth on the handshake:** the client presents a short-lived JWT (issued by the REST server at login) as
  a query param `?token=` or via the first `auth` frame. The WS server validates it, binds `user_id` to the
  connection, and **closes** unauthenticated sockets (code `4401`).
- One socket per browser tab carries **all** of a user's threads; the client multiplexes by subscribing to
  individual threads. No new socket is opened when switching agents.
- Authorization: `thread.subscribe` and `message.send` are checked against `project_members` for the
  thread's project. Unauthorized → `error` frame (code `4403`), no state change.

---

## 2. Event envelope

Every frame in **both** directions is a single JSON object with this shape:

```jsonc
{
  "type":      "message.created",   // dotted event name (tables below)
  "thread_id": "uuid | null",       // present for thread-scoped events; null for project-scoped
  "payload":   { /* event-specific */ },
  "ts":        "2026-06-20T10:15:03.221Z"  // ISO-8601 UTC
}
```

- `type` is the routing key on both the wire and the Redis channel.
- `thread_id` is `null` for project-scoped events (agent status, routing viz, commits) — those carry
  `project_id` inside `payload`.
- A per-client `client_msg_id` may be echoed in payloads to correlate optimistic UI sends with their
  persisted server result.

---

## 3. Client → server events

| `type` | Payload | Effect |
|---|---|---|
| `auth` | `{ token }` | Authenticate (if not via query param). |
| `thread.subscribe` | `{ thread_id }` | Join a thread's channel; server replies `thread.history` then live events. |
| `thread.unsubscribe` | `{ thread_id }` | Leave a thread's channel. |
| `message.send` | `{ thread_id, content, client_msg_id }` | User message → persisted, echoed as `message.created`, then enqueued for routing/agent. |
| `agent.interrupt` | `{ project_id, conversation_id?, agent_role?, reason }` | Manager interrupt/redirect — orchestrator halts/redirects the chain (audited). |
| `typing` | `{ thread_id, is_typing }` | User typing indicator (broadcast to thread). |
| `ping` | `{}` | Keepalive; server replies `pong`. |

### Example — user sends a message

```json
{
  "type": "message.send",
  "thread_id": "0b4f…room-coder",
  "payload": { "content": "Add input validation to the signup form", "client_msg_id": "c-8842" },
  "ts": "2026-06-20T10:15:03.000Z"
}
```

---

## 4. Server → client events

| `type` | Scope | Payload (key fields) |
|---|---|---|
| `connection.ack` | conn | `{ user_id }` |
| `thread.history` | thread | `{ thread_id, messages: [...] }` — sent right after subscribe |
| `message.created` | thread | full message row (see below) |
| `agent.typing` | thread | `{ agent_role, is_typing }` |
| `stream.start` | thread | `{ message_id, agent_role }` |
| `stream.delta` | thread | `{ message_id, delta }` — appended token(s) |
| `stream.end` | thread | `{ message_id }` — finalizes; a `message.created`/update carries final content |
| `agent.status` | project | `{ project_id, agent_role, status }` — status ∈ idle/thinking/coding/reviewing/… |
| `routing.update` | project | `{ conversation_id, from, to, hop_count, max_hops }` — routing visualization |
| `commit.created` | project | `{ commit_id, repo, sha, url, message_id, status }` |
| `system.notice` | thread/project | `{ level, text }` — e.g. "routing budget exhausted" |
| `error` | conn | `{ code, message }` |
| `pong` | conn | `{}` |

### Example — `message.created`

```json
{
  "type": "message.created",
  "thread_id": "0b4f…room-coder",
  "payload": {
    "id": "9d1c…",
    "project_id": "f17a…",
    "conversation_id": "55ab…",
    "sender": "coder",
    "receiver": "user",
    "type": "agent_message",
    "content": "Here's the validated signup handler…",
    "is_streaming": false,
    "created_at": "2026-06-20T10:15:09.880Z"
  },
  "ts": "2026-06-20T10:15:09.881Z"
}
```

### Example — `agent.status` (project-scoped, `thread_id: null`)

```json
{
  "type": "agent.status",
  "thread_id": null,
  "payload": { "project_id": "f17a…", "agent_role": "coder", "status": "coding" },
  "ts": "2026-06-20T10:15:04.100Z"
}
```

### Example — streaming a response

```json
{ "type": "stream.start", "thread_id": "0b4f…", "payload": { "message_id": "9d1c…", "agent_role": "coder" }, "ts": "…T10:15:05.0Z" }
{ "type": "stream.delta", "thread_id": "0b4f…", "payload": { "message_id": "9d1c…", "delta": "Here's the " },       "ts": "…T10:15:05.2Z" }
{ "type": "stream.delta", "thread_id": "0b4f…", "payload": { "message_id": "9d1c…", "delta": "validated signup…" }, "ts": "…T10:15:05.4Z" }
{ "type": "stream.end",   "thread_id": "0b4f…", "payload": { "message_id": "9d1c…" },                                "ts": "…T10:15:09.9Z" }
```

### Example — `routing.update` (message routing visualization)

```json
{
  "type": "routing.update",
  "thread_id": null,
  "payload": { "conversation_id": "55ab…", "from": "planner", "to": "architect", "hop_count": 3, "max_hops": 12 },
  "ts": "2026-06-20T10:15:06.500Z"
}
```

---

## 5. Redis pub/sub channel mapping

Producers (orchestrator, workers) `PUBLISH` to a channel; the WS server is `SUBSCRIBE`d and fans out to the
sockets that joined the corresponding thread/project.

| Event types | Redis channel | Fanned out to |
|---|---|---|
| `message.created`, `stream.*`, `agent.typing`, thread-scoped `system.notice` | `thread:{thread_id}` | sockets subscribed to that thread |
| `agent.status`, `routing.update`, `commit.created`, project `system.notice` | `project:{project_id}` | sockets in any thread of that project |

The producing process **persists to Postgres first** (or transactionally alongside), then publishes — so the
DB stays the source of truth and a reconnecting client rebuilds state from `thread.history` (REST/`thread.subscribe`),
never relying on the ephemeral bus alone.

---

## 6. Lifecycle of one streamed agent turn (end-to-end)

```
client ──message.send──▶ WS ──persist(user msg)──▶ Postgres
                          └─publish message.created ─▶ thread:{id} ─▶ client (echo)
                          └─enqueue routing job ─────▶ Redis queue

orchestrator ─consume─▶ decide target ─persist+audit─▶ publish routing.update ─▶ project:{id}
             └─enqueue agent job ──────▶ Redis queue

worker ─consume─▶ publish agent.status=thinking ─▶ project:{id}
        │ create assistant msg row (is_streaming=true)
        │ publish stream.start ─▶ thread:{id}
        │ for each provider token: publish stream.delta ─▶ thread:{id}
        │ finalize row (is_streaming=false); publish stream.end + message.created ─▶ thread:{id}
        └ publish agent.status=idle ─▶ project:{id}
```

---

## 7. Reliability & edge cases

- **Reconnect:** client re-subscribes; `thread.history` (with an optional `since` cursor) replays anything
  missed. No event depends solely on the bus.
- **Backpressure:** `stream.delta` may be coalesced server-side under load; `stream.end` always arrives and
  the persisted `message.created` is authoritative.
- **Loop budget hit:** orchestrator emits `system.notice` ("routing budget exhausted") + sets conversation
  `status=halted`; no further agent jobs enqueue (Architecture §5).
- **Heartbeat:** `ping`/`pong` every ~25s; server closes idle/zombie sockets.
- **Idempotency:** `client_msg_id` lets the client de-dupe its own echoed `message.created`.

**End of WebSocket design — completes Step 1 (architecture + schema + WS design). Awaiting approval before Step 2.**
