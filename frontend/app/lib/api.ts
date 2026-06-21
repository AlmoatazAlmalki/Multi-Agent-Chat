import { API_BASE } from "./config";
import type { AgentInfo, Commit, Message, Project, Thread, User } from "./types";

interface Token {
  access_token: string;
  token_type: string;
  user: User;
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
    throw new Error(detail);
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
  createProject: (b: { name: string; description?: string }, t: string) =>
    req<Project>("POST", "/projects", b, t),
  listThreads: (pid: string, t: string) =>
    req<Thread[]>("GET", `/projects/${pid}/threads`, undefined, t),
  listAgents: (pid: string, t: string) =>
    req<AgentInfo[]>("GET", `/projects/${pid}/agents`, undefined, t),
  threadMessages: (tid: string, t: string) =>
    req<Message[]>("GET", `/threads/${tid}/messages`, undefined, t),
  listCommits: (pid: string, t: string) =>
    req<Commit[]>("GET", `/projects/${pid}/commits`, undefined, t),
};
