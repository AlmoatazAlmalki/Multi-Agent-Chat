export type Role =
  | "user" | "manager" | "planner" | "architect" | "coder" | "qa" | "system";

export interface User {
  id: string;
  email: string;
  display_name: string;
}

export interface Project {
  id: string;
  name: string;
  description?: string | null;
  github_repo?: string | null;
  created_at: string;
  updated_at?: string;
}

export interface Thread {
  id: string;
  project_id: string;
  kind: string; // user_manager | agent_room | agent_to_agent
  agent_role?: string | null;
  title?: string | null;
}

export interface AgentInfo {
  id: string;
  project_id: string;
  role: string;
  status: string;
}

export interface Message {
  id: string;
  project_id: string;
  thread_id: string;
  conversation_id?: string | null;
  sender: Role;
  receiver?: Role | null;
  type: string;
  content: string;
  is_streaming: boolean;
  created_at?: string;
  optimistic?: boolean; // local-only: user message echoed instantly before the server round-trip
}

export interface Commit {
  id: string;
  project_id: string;
  repo: string;
  sha?: string | null;
  url?: string | null;
  status: string;
  commit_message?: string;
  created_at?: string;
}

export interface RoutingState {
  conversation_id: string;
  from: string | null;
  to: string | null;
  hop_count: number;
  max_hops: number;
  status: string;
}

// WebSocket event envelope (mirrors backend docs/03-websocket-design.md §2)
export interface Envelope<T = Record<string, unknown>> {
  type: string;
  thread_id?: string | null;
  payload: T;
  ts?: string;
}
