// Backend base URL. The frontend NEVER holds AI provider keys — it only talks to our backend.
export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE?.replace(/\/$/, "") ?? "http://localhost:8000";

// ws(s)://host/ws — derived from the API base so http->ws / https->wss line up.
export const WS_BASE = API_BASE.replace(/^http/, "ws") + "/ws";
