import { API_BASE } from "./config";
import type { AgentInfo, Commit, Message, Project, Thread, User } from "./types";

interface Token {
  access_token: string;
  token_type: string;
  user: User;
}

/** Error thrown by every failed request. `status` lets callers react to 401 (expired session). */
export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function req<T>(
  method: string,
  path: string,
  body?: unknown,
  token?: string | null
): Promise<T> {
  const headers: Record<string, string> = { "content-type": "application/json" };
  if (token) headers["authorization"] = `Bearer ${token}`;
  const res = await fetch(API_BASE + path, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const j = await res.json();
      if (j?.detail) detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export const api = {
  register: (b: { email: string; display_name: string; password: string }) =>
    req<Token>("POST", "/auth/register", b),
  login: (b: { email: string; password: string }) =>
    req<Token>("POST", "/auth/login", b),
  me: (t: string) => req<User>("GET", "/auth/me", undefined, t),
  listProjects: (t: string) => req<Project[]>("GET", "/projects", undefined, t),
  createProject: (b: { name: string; description?: string; private?: boolean }, t: string) =>
    req<Project>("POST", "/projects", b, t),
  githubStatus: (t: string) =>
    req<{ connected: boolean; login?: string | null }>("GET", "/auth/github", undefined, t),
  githubAuthorizeUrl: (t: string) =>
    req<{ authorize_url: string }>("GET", "/auth/github/authorize", undefined, t),
  githubDisconnect: (t: string) => req<void>("DELETE", "/auth/github", undefined, t),
  updateProject: (
    pid: string,
    b: { name?: string; description?: string | null; github_repo?: string | null },
    t: string
  ) => req<Project>("PATCH", `/projects/${pid}`, b, t),
  deleteProject: (pid: string, t: string) =>
    req<void>("DELETE", `/projects/${pid}`, undefined, t),
  listThreads: (pid: string, t: string) =>
    req<Thread[]>("GET", `/projects/${pid}/threads`, undefined, t),
  listAgents: (pid: string, t: string) =>
    req<AgentInfo[]>("GET", `/projects/${pid}/agents`, undefined, t),
  threadMessages: (tid: string, t: string) =>
    req<Message[]>("GET", `/threads/${tid}/messages`, undefined, t),
  listCommits: (pid: string, t: string) =>
    req<Commit[]>("GET", `/projects/${pid}/commits`, undefined, t),
};
