"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useSocket } from "../hooks/useSocket";
import { api, ApiError } from "../lib/api";
import { roleStyle, statusStyle } from "../lib/theme";
import MessageBody from "./MessageBody";
import type {
  AgentInfo, Envelope, Message, Project, RoutingState, Thread, User,
} from "../lib/types";

const AGENT_ROLES = ["manager", "planner", "architect", "coder", "qa"];

type Msgs = Record<string, Message[]>;

function upsert(rec: Msgs, tid: string, m: Message): Msgs {
  const list = rec[tid] ? [...rec[tid]] : [];
  const idx = list.findIndex((x) => x.id === m.id);
  if (idx >= 0) list[idx] = { ...list[idx], ...m };
  else list.push(m);
  return { ...rec, [tid]: list };
}
function patch(rec: Msgs, tid: string, id: string, fn: (m: Message) => Message): Msgs {
  const list = rec[tid];
  if (!list) return rec;
  return { ...rec, [tid]: list.map((x) => (x.id === id ? fn(x) : x)) };
}

function threadLabel(t: Thread): string {
  if (t.kind === "user_manager") return "Main · team chat";
  if (t.kind === "agent_room") return `${(t.agent_role ?? "").replace(/^\w/, (c) => c.toUpperCase())} room`;
  return t.title ?? t.kind;
}

// The linear agent chain (order matters for the routing visualization).
const CHAIN = ["manager", "planner", "architect", "coder", "qa"] as const;

// Present-tense verb shown in the live "… is working" banner, per agent status.
const STATUS_VERB: Record<string, string> = {
  thinking: "is thinking", planning: "is planning", coding: "is coding",
  reviewing: "is reviewing", testing: "is testing", waiting: "is waiting",
};

/** Three bouncing dots — the classic "typing…" affordance. */
function TypingDots({ className = "" }: { className?: string }) {
  return (
    <span className={`inline-flex items-center gap-1 ${className}`}>
      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-current [animation-delay:-0.3s]" />
      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-current [animation-delay:-0.15s]" />
      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-current" />
    </span>
  );
}

/** Round role avatar: colored disc with the role's initial. */
function Avatar({ role }: { role: string }) {
  const rs = roleStyle(role);
  return (
    <span
      title={rs.label}
      className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs font-bold text-neutral-950 ${rs.dot}`}
    >
      {rs.label[0]}
    </span>
  );
}

/** "14:32" clock label from an ISO timestamp. */
function clock(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/** Compact "saved 3m ago" style label from an ISO timestamp. */
function relTime(iso?: string): string {
  if (!iso) return "";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const s = Math.max(0, Math.round((Date.now() - then) / 1000));
  if (s < 60) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.round(h / 24);
  return `${d}d ago`;
}

export default function Workspace({
  token, user, onLogout,
}: {
  token: string;
  user: User;
  onLogout: () => void;
}) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState<string | null>(null);
  const [threads, setThreads] = useState<Thread[]>([]);
  const [threadId, setThreadId] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<Msgs>({});
  const [agents, setAgents] = useState<AgentInfo[]>([]);
  const [routing, setRouting] = useState<RoutingState | null>(null);
  const [notices, setNotices] = useState<{ level: string; text: string; ts: string }[]>([]);
  const [commits, setCommits] = useState<{ id: string; repo: string; status: string; url?: string | null }[]>([]);
  const [composer, setComposer] = useState("");
  const [newProject, setNewProject] = useState("");
  const [projectError, setProjectError] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [pendingDelete, setPendingDelete] = useState<Project | null>(null);
  const [github, setGithub] = useState<{ connected: boolean; login?: string | null }>({ connected: false });
  const [newProjectPrivate, setNewProjectPrivate] = useState(true);
  const [banner, setBanner] = useState<string | null>(null);

  // Any 401 means the JWT expired mid-session: bounce to login instead of silently failing.
  const handleApiError = useCallback(
    (e: unknown, fallback: string) => {
      if (e instanceof ApiError && e.status === 401) {
        onLogout();
        return;
      }
      setProjectError(e instanceof Error ? e.message : fallback);
    },
    [onLogout]
  );

  const threadIdRef = useRef<string | null>(null);
  threadIdRef.current = threadId;
  const projectIdRef = useRef<string | null>(null);
  projectIdRef.current = projectId;
  const subscribed = useRef<Set<string>>(new Set());
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const onEvent = useCallback((e: Envelope) => {
    const p = e.payload as Record<string, unknown>;
    // Project-scoped events (no thread_id) may arrive from any project this socket has touched;
    // ignore ones that aren't for the active project.
    const samePid = (pid: unknown) => pid == null || pid === projectIdRef.current;
    switch (e.type) {
      case "thread.history":
        setMsgs((prev) => ({ ...prev, [p.thread_id as string]: p.messages as Message[] }));
        break;
      case "message.created": {
        const m = p as unknown as Message;
        setMsgs((prev) => {
          let list = prev[m.thread_id] ? [...prev[m.thread_id]] : [];
          // The server's authoritative copy replaces our instantly-shown optimistic echo.
          if (m.sender === "user") {
            list = list.filter((x) => !(x.optimistic && x.content === m.content));
          }
          const idx = list.findIndex((x) => x.id === m.id);
          if (idx >= 0) list[idx] = { ...list[idx], ...m };
          else list.push(m);
          return { ...prev, [m.thread_id]: list };
        });
        break;
      }
      case "stream.start": {
        const tid = e.thread_id as string;
        setMsgs((prev) =>
          upsert(prev, tid, {
            id: p.message_id as string, project_id: "", thread_id: tid,
            sender: p.agent_role as Message["sender"], type: "agent_message",
            content: "", is_streaming: true,
          })
        );
        break;
      }
      case "stream.delta": {
        const tid = e.thread_id as string;
        setMsgs((prev) => patch(prev, tid, p.message_id as string, (m) => ({ ...m, content: m.content + (p.delta as string) })));
        break;
      }
      case "stream.end": {
        const tid = e.thread_id as string;
        setMsgs((prev) => patch(prev, tid, p.message_id as string, (m) => ({ ...m, is_streaming: false })));
        break;
      }
      case "agent.status":
        if (p.project_id === projectIdRef.current) {
          setAgents((prev) => prev.map((a) => (a.role === p.agent_role ? { ...a, status: p.status as string } : a)));
        }
        break;
      case "routing.update":
        if (samePid(p.project_id)) setRouting(p as unknown as RoutingState);
        break;
      case "commit.created":
        if (samePid(p.project_id)) {
          setCommits((prev) => {
            const v = { id: p.commit_id as string, repo: p.repo as string, status: p.status as string, url: (p.url as string) ?? null };
            return prev.some((c) => c.id === v.id) ? prev : [v, ...prev];
          });
        }
        break;
      case "system.notice":
        if (samePid(p.project_id)) {
          setNotices((prev) =>
            [{ level: (p.level as string) ?? "info", text: (p.text as string) ?? "", ts: new Date().toLocaleTimeString() }, ...prev].slice(0, 30)
          );
        }
        break;
      default:
        break;
    }
  }, []);

  const { status, send } = useSocket(token, onEvent);

  useEffect(() => {
    api.listProjects(token).then((ps) => {
      setProjects(ps);
      setProjectError(null);
      if (ps.length && !projectIdRef.current) setProjectId(ps[0].id);
    }).catch((e) => handleApiError(e, "Failed to load projects"));
  }, [token, handleApiError]);

  // GitHub connection status + one-time handling of the OAuth return (?github=connected|error).
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const outcome = params.get("github");
    if (outcome) {
      const login = params.get("login");
      setBanner(
        outcome === "connected"
          ? `GitHub connected${login ? ` as @${login}` : ""} — new projects get their own repo.`
          : "GitHub connection failed. Please try again."
      );
      // Scrub the query params so a refresh doesn't re-trigger the banner.
      window.history.replaceState({}, "", window.location.pathname);
      setTimeout(() => setBanner(null), 6000);
    }
    api.githubStatus(token).then(setGithub).catch(() => {});
  }, [token]);

  useEffect(() => {
    setRouting(null);
    setNotices([]);
    setCommits([]);
    if (!projectId) { setThreads([]); setAgents([]); setThreadId(null); return; }
    api.listThreads(projectId, token).then((ts) => {
      setThreads(ts);
      const main = ts.find((t) => t.kind === "user_manager") ?? ts[0];
      setThreadId(main ? main.id : null);
    }).catch(() => {});
    api.listAgents(projectId, token).then(setAgents).catch(() => {});
    api.listCommits(projectId, token)
      .then((cs) => setCommits(cs.map((c) => ({ id: c.id, repo: c.repo, status: c.status, url: c.url ?? null }))))
      .catch(() => {});
  }, [projectId, token]);

  // (Re)subscribe on (re)connect and on thread change.
  useEffect(() => {
    if (status === "open") {
      subscribed.current = new Set();
      if (threadIdRef.current) {
        send("thread.subscribe", { thread_id: threadIdRef.current });
        subscribed.current.add(threadIdRef.current);
      }
    }
  }, [status, send]);
  useEffect(() => {
    if (status === "open" && threadId && !subscribed.current.has(threadId)) {
      send("thread.subscribe", { thread_id: threadId });
      subscribed.current.add(threadId);
    }
  }, [threadId, status, send]);

  const list = threadId ? msgs[threadId] ?? [] : [];
  // Working-agent identity is a dep so the view also scrolls when the live typing bubble appears.
  const workingKey = agents.find((a) => a.status !== "idle" && a.status !== "error")?.role ?? "";
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [list, workingKey]);

  async function createProject() {
    const name = newProject.trim();
    if (!name) return;
    try {
      const p = await api.createProject({ name, private: newProjectPrivate }, token);
      setNewProject("");
      setProjectError(null);
      setProjects((prev) => [p, ...prev]);
      setProjectId(p.id);
      if (github.connected && !p.github_repo) {
        setBanner("Project created, but its GitHub repo couldn't be created (name taken or API error).");
        setTimeout(() => setBanner(null), 6000);
      }
    } catch (e) {
      handleApiError(e, "Failed to create project");
    }
  }

  async function connectGithub() {
    try {
      const { authorize_url } = await api.githubAuthorizeUrl(token);
      window.location.href = authorize_url; // leaves the app; returns to ?github=connected
    } catch (e) {
      handleApiError(e, "Could not start GitHub connect");
    }
  }

  async function disconnectGithub() {
    try {
      await api.githubDisconnect(token);
      setGithub({ connected: false });
    } catch (e) {
      handleApiError(e, "Could not disconnect GitHub");
    }
  }

  function startRename(p: Project) {
    setEditingId(p.id);
    setEditName(p.name);
  }

  async function commitRename() {
    const id = editingId;
    const name = editName.trim();
    if (!id) return;
    const current = projects.find((p) => p.id === id);
    if (!name || name === current?.name) { setEditingId(null); return; }
    try {
      const updated = await api.updateProject(id, { name }, token);
      setProjects((prev) => prev.map((p) => (p.id === id ? updated : p)));
      setProjectError(null);
    } catch (e) {
      handleApiError(e, "Failed to rename project");
    } finally {
      setEditingId(null);
    }
  }

  async function confirmDelete() {
    const p = pendingDelete;
    if (!p) return;
    try {
      await api.deleteProject(p.id, token);
      setProjects((prev) => {
        const next = prev.filter((x) => x.id !== p.id);
        if (projectIdRef.current === p.id) setProjectId(next.length ? next[0].id : null);
        return next;
      });
      setProjectError(null);
    } catch (e) {
      handleApiError(e, "Failed to delete project");
    } finally {
      setPendingDelete(null);
    }
  }

  function sendMessage() {
    const text = composer.trim();
    if (!text || !threadId || status !== "open") return; // don't drop the message on a closed socket
    // Optimistic echo — show the message instantly; the server's copy replaces it on round-trip.
    const temp: Message = {
      id: `tmp-${Date.now()}`, project_id: projectId ?? "", thread_id: threadId,
      sender: "user", type: "user_message", content: text, is_streaming: false,
      optimistic: true, created_at: new Date().toISOString(),
    };
    setMsgs((prev) => upsert(prev, threadId, temp));
    send("message.send", { thread_id: threadId, content: text });
    setComposer("");
  }

  function stopConversation() {
    if (!projectId || !routing?.conversation_id) return;
    send("agent.interrupt", {
      project_id: projectId,
      conversation_id: routing.conversation_id,
      reason: "user_stop",
    });
  }

  const activeThread = threads.find((t) => t.id === threadId) ?? null;
  const dot = status === "open" ? "bg-emerald-400" : status === "connecting" ? "bg-amber-400" : "bg-red-400";

  // Live status: an agent is "working" only while actively producing; "waiting" means it paused for
  // the user (NEEDS_INPUT) — a distinct state we surface differently so we don't fake a typing bubble.
  const WORKING = ["thinking", "planning", "coding", "reviewing", "testing"];
  const workingAgent = agents.find((a) => WORKING.includes(a.status)) ?? null;
  const awaitingAgent = agents.find((a) => a.status === "waiting") ?? null;
  const awaitingInput = routing?.status === "awaiting" || !!awaitingAgent;
  const chainActive = routing?.status === "active" && !!routing?.conversation_id;
  const isMainThread = activeThread?.kind === "user_manager";

  // Indices used by the routing chain visualization.
  const routeToIdx = chainActive && routing?.to ? CHAIN.indexOf(routing.to as (typeof CHAIN)[number]) : -1;
  const routeFromIdx = routing?.from ? CHAIN.indexOf(routing.from as (typeof CHAIN)[number]) : -1;
  const chainProgress =
    routing?.status === "completed" ? 100
    : routeToIdx >= 0 ? (routeToIdx / (CHAIN.length - 1)) * 100
    : routeFromIdx >= 0 ? (routeFromIdx / (CHAIN.length - 1)) * 100
    : 0;
  function chipState(i: number): "done" | "current" | "pending" | "stopped" {
    if (!routing) return "pending";
    if (routing.status === "completed") return "done";
    if (routing.status === "halted") return i <= routeFromIdx ? "done" : "stopped";
    if (routing.status === "awaiting") {
      if (i < routeFromIdx) return "done";
      if (i === routeFromIdx) return "current";
      return "pending";
    }
    if (routeToIdx === -1) return "pending";
    if (i < routeToIdx) return "done";
    if (i === routeToIdx) return "current";
    return "pending";
  }

  return (
    <div className="relative flex h-screen w-full overflow-hidden bg-[#0a0a0b] text-sm">
      {/* Ambient glow behind the glass shell */}
      <div aria-hidden className="pointer-events-none absolute inset-0 z-0">
        <div className="glow-orb left-[-6%] top-[-8%] h-[360px] w-[360px] bg-violet-700/25" />
        <div className="glow-orb bottom-[-10%] right-[8%] h-[420px] w-[420px] bg-indigo-700/20" style={{ animationDelay: "-8s" }} />
      </div>

      {banner && (
        <div className="glass-strong fixed left-1/2 top-4 z-50 -translate-x-1/2 rounded-full px-4 py-2 text-xs text-violet-100 shadow-xl">
          {banner}
        </div>
      )}
      {/* Sidebar */}
      <aside className="glass relative z-10 flex w-64 shrink-0 flex-col border-y-0 border-l-0 border-r border-white/10">
        <div className="flex items-center justify-between border-b border-white/10 px-3 py-3">
          <span className="flex items-center gap-2">
            <span className="flex h-6 w-6 items-center justify-center rounded-lg bg-gradient-to-br from-violet-500 to-indigo-600 text-xs font-black text-white shadow-lg shadow-violet-600/30">C</span>
            <span className="font-semibold tracking-tight">Cortex AI</span>
          </span>
          <span className={`h-2 w-2 rounded-full ${dot} shadow-[0_0_8px_currentColor]`} title={status} />
        </div>

        <div className="px-3 py-2 text-[11px] uppercase tracking-wide text-neutral-500">Projects</div>
        <div className="flex gap-1 px-3 pb-2">
          <input
            value={newProject}
            onChange={(e) => setNewProject(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && createProject()}
            placeholder="New project…"
            className="min-w-0 flex-1 rounded-md border border-neutral-700 bg-neutral-950 px-2 py-1 text-xs outline-none focus:border-violet-500"
          />
          <button onClick={createProject} className="rounded-md bg-violet-600 px-2 text-xs hover:bg-violet-500">+</button>
        </div>
        <div className="flex items-center gap-1.5 px-3 pb-2 text-[10px] text-neutral-500">
          <span className="uppercase tracking-wide">New repo:</span>
          <button
            onClick={() => setNewProjectPrivate(true)}
            className={`rounded px-1.5 py-0.5 ${newProjectPrivate ? "bg-neutral-700 text-neutral-100" : "text-neutral-500 hover:text-neutral-300"}`}
          >
            🔒 Private
          </button>
          <button
            onClick={() => setNewProjectPrivate(false)}
            className={`rounded px-1.5 py-0.5 ${!newProjectPrivate ? "bg-neutral-700 text-neutral-100" : "text-neutral-500 hover:text-neutral-300"}`}
          >
            🌐 Public
          </button>
        </div>
        {projectError && (
          <div className="mx-3 mb-2 rounded-md border border-red-900/60 bg-red-950/40 px-2 py-1.5 text-[11px] text-red-300">
            {projectError}
          </div>
        )}
        <div className="max-h-52 overflow-y-auto px-2">
          {projects.map((p) => {
            const active = p.id === projectId;
            if (editingId === p.id) {
              return (
                <input
                  key={p.id}
                  autoFocus
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  onBlur={commitRename}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") commitRename();
                    if (e.key === "Escape") setEditingId(null);
                  }}
                  className="mb-0.5 w-full rounded-md border border-violet-500 bg-neutral-950 px-2 py-1.5 text-xs outline-none"
                />
              );
            }
            return (
              <div
                key={p.id}
                className={`group mb-0.5 flex items-center gap-1 rounded-md px-2 py-1.5 ${
                  active ? "bg-neutral-800 text-neutral-100" : "text-neutral-400 hover:bg-neutral-800/50"
                }`}
              >
                <button onClick={() => setProjectId(p.id)} className="flex min-w-0 flex-1 flex-col text-left">
                  <span className="truncate">{p.name}</span>
                  {p.updated_at && (
                    <span className="truncate text-[10px] text-neutral-500">saved {relTime(p.updated_at)}</span>
                  )}
                </button>
                <button
                  title="Rename"
                  onClick={() => startRename(p)}
                  className="shrink-0 rounded p-1 text-neutral-500 opacity-0 transition hover:text-neutral-200 group-hover:opacity-100"
                >
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M12 20h9" /><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z" /></svg>
                </button>
                <button
                  title="Delete"
                  onClick={() => setPendingDelete(p)}
                  className="shrink-0 rounded p-1 text-neutral-500 opacity-0 transition hover:text-red-400 group-hover:opacity-100"
                >
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M3 6h18" /><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" /></svg>
                </button>
              </div>
            );
          })}
          {!projects.length && <div className="px-2 py-1 text-xs text-neutral-600">No projects yet.</div>}
        </div>

        <div className="mt-2 px-3 py-2 text-[11px] uppercase tracking-wide text-neutral-500">Threads</div>
        <div className="flex-1 overflow-y-auto px-2">
          {threads.map((t) => (
            <button
              key={t.id}
              onClick={() => setThreadId(t.id)}
              className={`mb-0.5 flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left ${
                t.id === threadId ? "bg-neutral-800 text-neutral-100" : "text-neutral-400 hover:bg-neutral-800/50"
              }`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${roleStyle(t.agent_role ?? "manager").dot}`} />
              <span className="truncate">{threadLabel(t)}</span>
            </button>
          ))}
        </div>

        {/* GitHub connection — each user links their OWN account; projects get their own repo. */}
        <div className="border-t border-neutral-800 px-3 py-2">
          {github.connected ? (
            <div className="flex items-center justify-between gap-2">
              <span className="flex min-w-0 items-center gap-1.5 text-xs text-neutral-300">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" className="shrink-0 text-emerald-400"><path d="M12 2C6.48 2 2 6.58 2 12.25c0 4.53 2.87 8.37 6.84 9.73.5.1.68-.22.68-.49l-.01-1.9c-2.78.62-3.37-1.2-3.37-1.2-.46-1.18-1.11-1.5-1.11-1.5-.9-.63.07-.62.07-.62 1 .07 1.53 1.05 1.53 1.05.89 1.56 2.34 1.11 2.91.85.09-.66.35-1.11.63-1.37-2.22-.26-4.56-1.14-4.56-5.06 0-1.12.39-2.03 1.03-2.75-.1-.26-.45-1.3.1-2.7 0 0 .84-.28 2.75 1.05a9.34 9.34 0 0 1 5 0c1.91-1.33 2.75-1.05 2.75-1.05.55 1.4.2 2.44.1 2.7.64.72 1.03 1.63 1.03 2.75 0 3.93-2.34 4.79-4.57 5.05.36.32.68.94.68 1.9l-.01 2.82c0 .27.18.6.69.49A10.03 10.03 0 0 0 22 12.25C22 6.58 17.52 2 12 2Z" /></svg>
                <span className="truncate">@{github.login}</span>
              </span>
              <button onClick={disconnectGithub} className="shrink-0 text-[11px] text-neutral-500 hover:text-red-300">
                Disconnect
              </button>
            </div>
          ) : (
            <button
              onClick={connectGithub}
              className="flex w-full items-center justify-center gap-1.5 rounded-md border border-neutral-700 bg-neutral-800/60 px-2 py-1.5 text-xs text-neutral-200 transition hover:border-neutral-600 hover:bg-neutral-800"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.48 2 2 6.58 2 12.25c0 4.53 2.87 8.37 6.84 9.73.5.1.68-.22.68-.49l-.01-1.9c-2.78.62-3.37-1.2-3.37-1.2-.46-1.18-1.11-1.5-1.11-1.5-.9-.63.07-.62.07-.62 1 .07 1.53 1.05 1.53 1.05.89 1.56 2.34 1.11 2.91.85.09-.66.35-1.11.63-1.37-2.22-.26-4.56-1.14-4.56-5.06 0-1.12.39-2.03 1.03-2.75-.1-.26-.45-1.3.1-2.7 0 0 .84-.28 2.75 1.05a9.34 9.34 0 0 1 5 0c1.91-1.33 2.75-1.05 2.75-1.05.55 1.4.2 2.44.1 2.7.64.72 1.03 1.63 1.03 2.75 0 3.93-2.34 4.79-4.57 5.05.36.32.68.94.68 1.9l-.01 2.82c0 .27.18.6.69.49A10.03 10.03 0 0 0 22 12.25C22 6.58 17.52 2 12 2Z" /></svg>
              Connect GitHub
            </button>
          )}
        </div>

        <div className="border-t border-neutral-800 px-3 py-2">
          <div className="truncate text-xs text-neutral-400">{user.email}</div>
          <button onClick={onLogout} className="mt-1 text-xs text-neutral-500 hover:text-neutral-300">Sign out</button>
        </div>
      </aside>

      {/* Chat */}
      <main className="relative z-10 flex min-w-0 flex-1 flex-col">
        <header className="glass flex items-center justify-between gap-3 border-x-0 border-t-0 border-b border-white/10 px-4 py-3">
          <div className="min-w-0">
            <div className="font-medium">{activeThread ? threadLabel(activeThread) : "Select a project"}</div>
            <div className="mt-0.5 flex items-center gap-1.5 truncate text-xs text-neutral-500">
              {awaitingInput ? (
                <span className="flex items-center gap-1.5 font-medium text-amber-300">
                  ⏸ Waiting for your reply — answer above to continue
                </span>
              ) : workingAgent ? (
                <span className={`flex items-center gap-1.5 ${roleStyle(workingAgent.role).text}`}>
                  <TypingDots />
                  {roleStyle(workingAgent.role).label} {STATUS_VERB[workingAgent.status] ?? "is working"}…
                </span>
              ) : isMainThread ? (
                "Messages route through the team: Manager → Planner → Architect → Coder → QA"
              ) : activeThread ? (
                "Direct chat with this agent"
              ) : (
                "Create or pick a project to begin"
              )}
            </div>
          </div>
          {chainActive && (
            <button
              onClick={stopConversation}
              title="Stop the running agent chain"
              className="flex shrink-0 items-center gap-1.5 rounded-lg border border-red-900/60 bg-red-950/40 px-3 py-1.5 text-xs font-medium text-red-300 transition hover:bg-red-900/50"
            >
              <span className="h-2 w-2 rounded-[2px] bg-red-400" /> Stop
            </button>
          )}
        </header>

        <div ref={scrollRef} className="flex-1 space-y-3 overflow-y-auto px-4 py-4">
          {list.map((m) => {
            const rs = roleStyle(m.sender);
            const isUser = m.sender === "user";

            if (m.sender === "system") {
              return (
                <div key={m.id} className="msg-in flex justify-center">
                  <div className="glass max-w-[85%] rounded-full px-3.5 py-1.5 text-center text-[12px] text-neutral-300">
                    {m.content}
                  </div>
                </div>
              );
            }

            return (
              <div
                key={m.id}
                className={`msg-in flex gap-2.5 ${isUser ? "flex-row-reverse" : ""} ${m.optimistic ? "opacity-60" : ""}`}
              >
                <Avatar role={m.sender} />
                <div className={`flex min-w-0 max-w-[82%] flex-col ${isUser ? "items-end" : "items-start"}`}>
                  <div className="mb-1 flex items-center gap-2">
                    <span className={`text-xs font-medium ${rs.text}`}>{rs.label}</span>
                    {m.receiver && m.receiver !== "user" && (
                      <span className="text-[10px] text-neutral-600">→ {m.receiver}</span>
                    )}
                    {m.is_streaming && (
                      <span className="flex items-center gap-1 text-[10px] text-neutral-500">
                        <TypingDots className="text-neutral-500" /> streaming
                      </span>
                    )}
                    {m.optimistic && <span className="text-[10px] text-neutral-500">sending…</span>}
                    {m.created_at && !m.optimistic && !m.is_streaming && (
                      <span className="text-[10px] text-neutral-600">{clock(m.created_at)}</span>
                    )}
                  </div>
                  <div
                    className={`min-w-0 rounded-2xl px-3.5 py-2.5 backdrop-blur-md ${
                      isUser
                        ? "rounded-tr-sm border border-sky-400/20 bg-sky-500/10"
                        : "rounded-tl-sm border border-white/10 bg-white/[0.06]"
                    }`}
                  >
                    {m.is_streaming ? (
                      <div className="whitespace-pre-wrap break-words text-[13px] leading-relaxed">
                        {m.content || "…"}
                      </div>
                    ) : (
                      <MessageBody content={m.content} />
                    )}
                  </div>
                </div>
              </div>
            );
          })}

          {/* Live "typing" bubble for the agent currently mid-turn (unless it's already streaming). */}
          {workingAgent &&
            (isMainThread || activeThread?.agent_role === workingAgent.role) &&
            !list.some((m) => m.is_streaming) && (
              <div className="flex gap-2.5">
                <Avatar role={workingAgent.role} />
                <div className="flex flex-col items-start">
                  <div className={`mb-1 text-xs font-medium ${roleStyle(workingAgent.role).text}`}>
                    {roleStyle(workingAgent.role).label}
                  </div>
                  <div className="rounded-2xl rounded-tl-sm border border-neutral-800 bg-neutral-900/70 px-4 py-3 text-neutral-500">
                    <TypingDots />
                  </div>
                </div>
              </div>
            )}

          {!list.length && !workingAgent && (
            <div className="mt-10 text-center text-sm text-neutral-600">
              {activeThread ? "No messages yet — say something below." : "No thread selected."}
            </div>
          )}
        </div>

        <div className="glass border-x-0 border-b-0 border-t border-white/10 p-3">
          <div className="glass-strong flex items-end gap-2 rounded-2xl p-1.5">
            <textarea
              value={composer}
              onChange={(e) => setComposer(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage(); }
              }}
              rows={1}
              placeholder={activeThread ? "Message the team…  (Enter to send, Shift+Enter for newline)" : "Pick a thread first"}
              disabled={!activeThread}
              className="max-h-32 min-h-[38px] flex-1 resize-none bg-transparent px-3 py-2 text-[13px] outline-none placeholder:text-neutral-500 disabled:opacity-50"
            />
            <button
              onClick={sendMessage}
              disabled={!activeThread || !composer.trim() || status !== "open"}
              className="rounded-xl bg-gradient-to-r from-violet-600 to-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-lg shadow-violet-600/25 transition hover:scale-[1.03] hover:shadow-violet-500/40 disabled:opacity-40 disabled:shadow-none disabled:hover:scale-100"
              title={status !== "open" ? `socket ${status}` : undefined}
            >
              Send
            </button>
          </div>
        </div>
      </main>

      {/* Right panel */}
      <aside className="glass relative z-10 flex w-72 shrink-0 flex-col gap-4 overflow-y-auto border-y-0 border-r-0 border-l border-white/10 p-3">
        <section>
          <div className="mb-2 text-[11px] uppercase tracking-wide text-neutral-500">Agents</div>
          <div className="space-y-1.5">
            {AGENT_ROLES.map((role) => {
              const a = agents.find((x) => x.role === role);
              const st = a?.status ?? "idle";
              const rs = roleStyle(role);
              return (
                <div key={role} className="flex items-center justify-between rounded-md bg-neutral-900/60 px-2 py-1.5">
                  <div className="flex items-center gap-2">
                    <span className={`h-2 w-2 rounded-full ${rs.dot}`} />
                    <span className="text-xs">{rs.label}</span>
                  </div>
                  <span className={`rounded px-1.5 py-0.5 text-[10px] ${statusStyle(st)}`}>{st}</span>
                </div>
              );
            })}
          </div>
        </section>

        <section>
          <div className="mb-2 text-[11px] uppercase tracking-wide text-neutral-500">Routing</div>
          {routing ? (
            <div className="rounded-md bg-neutral-900/60 p-2.5 text-xs">
              {/* Chain: manager → planner → architect → coder → qa, lit up step by step. */}
              <div className="mb-2.5 flex items-center">
                {CHAIN.map((role, i) => {
                  const s = chipState(i);
                  const rs = roleStyle(role);
                  const chip =
                    s === "pending" ? "bg-neutral-800 text-neutral-600"
                    : s === "stopped" ? "bg-red-900/50 text-red-300"
                    : `${rs.dot} text-neutral-950`;
                  return (
                    <div key={role} className="flex flex-1 items-center last:flex-none">
                      <div
                        title={`${rs.label} · ${s}`}
                        className={`relative flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[10px] font-bold ${chip}`}
                      >
                        {s === "current" && (
                          <span className={`absolute inset-0 animate-ping rounded-full ${rs.dot} opacity-60`} />
                        )}
                        <span className="relative">{rs.label[0]}</span>
                      </div>
                      {i < CHAIN.length - 1 && (
                        <div
                          className={`h-0.5 flex-1 transition-colors duration-500 ${
                            chipState(i) === "done" ? "bg-violet-500" : "bg-neutral-700"
                          }`}
                        />
                      )}
                    </div>
                  );
                })}
              </div>

              <div className="flex items-center justify-between text-[11px] text-neutral-500">
                <span>hop {routing.hop_count}/{routing.max_hops}</span>
                <span
                  className={`rounded px-1.5 py-0.5 ${
                    routing.status === "halted" ? "bg-red-500/20 text-red-300"
                      : routing.status === "awaiting" ? "bg-amber-500/20 text-amber-300"
                      : routing.status === "active" ? "bg-emerald-500/20 text-emerald-300"
                      : "bg-neutral-700/60 text-neutral-300"
                  }`}
                >
                  {routing.status === "awaiting" ? "waiting for you" : routing.status}
                </span>
              </div>
              <div className="mt-1.5 h-1 w-full overflow-hidden rounded bg-neutral-800">
                <div
                  className={`h-full transition-all duration-500 ease-out ${
                    routing.status === "halted" ? "bg-red-400"
                      : routing.status === "awaiting" ? "bg-amber-400"
                      : "bg-violet-400"
                  }`}
                  style={{ width: `${Math.min(100, chainProgress)}%` }}
                />
              </div>
            </div>
          ) : (
            <div className="rounded-md bg-neutral-900/60 px-2 py-2 text-[11px] text-neutral-600">No active routing.</div>
          )}
        </section>

        <section>
          <div className="mb-2 text-[11px] uppercase tracking-wide text-neutral-500">Activity</div>
          <div className="space-y-1">
            {notices.map((n, i) => (
              <div key={i} className="rounded bg-neutral-900/60 px-2 py-1 text-[11px] text-neutral-400">
                <span className="text-neutral-600">{n.ts} </span>
                {n.text}
              </div>
            ))}
            {!notices.length && <div className="px-2 text-[11px] text-neutral-600">No activity yet.</div>}
          </div>
        </section>

        <section>
          <div className="mb-2 text-[11px] uppercase tracking-wide text-neutral-500">GitHub commits</div>
          <div className="space-y-1">
            {commits.map((c) => (
              <div key={c.id} className="rounded-md bg-neutral-900/60 px-2 py-1.5 text-[11px]">
                <div className="flex items-center justify-between">
                  <span className="truncate text-neutral-300">{c.repo}</span>
                  <span
                    className={`ml-2 shrink-0 rounded px-1.5 py-0.5 ${
                      c.status === "pushed" ? "bg-emerald-500/20 text-emerald-300"
                        : c.status === "failed" ? "bg-red-500/20 text-red-300"
                        : "bg-neutral-700/60 text-neutral-300"
                    }`}
                  >
                    {c.status}
                  </span>
                </div>
                {c.url && (
                  <a href={c.url} target="_blank" rel="noreferrer" className="mt-0.5 block truncate text-sky-400 hover:underline">
                    {c.url}
                  </a>
                )}
              </div>
            ))}
            {!commits.length && (
              <div className="rounded-md border border-dashed border-neutral-800 px-2 py-3 text-center text-[11px] text-neutral-600">
                None yet — appears when QA approves a run.
              </div>
            )}
          </div>
        </section>
      </aside>

      {/* Delete confirmation */}
      {pendingDelete && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
          onClick={() => setPendingDelete(null)}
        >
          <div
            className="w-full max-w-sm rounded-2xl border border-neutral-800 bg-neutral-900 p-5 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-1 text-base font-medium">Delete project</div>
            <p className="mb-4 text-sm text-neutral-400">
              Delete <span className="font-medium text-neutral-200">{pendingDelete.name}</span> and all its
              threads, messages and history? This cannot be undone.
            </p>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setPendingDelete(null)}
                className="rounded-lg border border-neutral-700 px-3 py-1.5 text-sm text-neutral-300 hover:bg-neutral-800"
              >
                Cancel
              </button>
              <button
                onClick={confirmDelete}
                className="rounded-lg bg-red-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-red-500"
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
