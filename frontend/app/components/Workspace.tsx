"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useSocket } from "../hooks/useSocket";
import { api } from "../lib/api";
import { roleStyle, statusStyle } from "../lib/theme";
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
        setMsgs((prev) => upsert(prev, m.thread_id, m));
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
      if (ps.length && !projectIdRef.current) setProjectId(ps[0].id);
    }).catch(() => {});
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
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [list]);

  async function createProject() {
    const name = newProject.trim();
    if (!name) return;
    try {
      const p = await api.createProject({ name }, token);
      setNewProject("");
      setProjects((prev) => [p, ...prev]);
      setProjectId(p.id);
    } catch { /* surfaced elsewhere */ }
  }

  function sendMessage() {
    const text = composer.trim();
    if (!text || !threadId || status !== "open") return; // don't drop the message on a closed socket
    send("message.send", { thread_id: threadId, content: text });
    setComposer("");
  }

  const activeThread = threads.find((t) => t.id === threadId) ?? null;
  const dot = status === "open" ? "bg-emerald-400" : status === "connecting" ? "bg-amber-400" : "bg-red-400";

  return (
    <div className="flex h-screen w-full overflow-hidden text-sm">
      {/* Sidebar */}
      <aside className="flex w-64 shrink-0 flex-col border-r border-neutral-800 bg-neutral-900/40">
        <div className="flex items-center justify-between border-b border-neutral-800 px-3 py-3">
          <span className="font-medium">Multi-Agent</span>
          <span className={`h-2 w-2 rounded-full ${dot}`} title={status} />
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
        <div className="max-h-40 overflow-y-auto px-2">
          {projects.map((p) => (
            <button
              key={p.id}
              onClick={() => setProjectId(p.id)}
              className={`mb-0.5 block w-full truncate rounded-md px-2 py-1.5 text-left ${
                p.id === projectId ? "bg-neutral-800 text-neutral-100" : "text-neutral-400 hover:bg-neutral-800/50"
              }`}
            >
              {p.name}
            </button>
          ))}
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

        <div className="border-t border-neutral-800 px-3 py-2">
          <div className="truncate text-xs text-neutral-400">{user.email}</div>
          <button onClick={onLogout} className="mt-1 text-xs text-neutral-500 hover:text-neutral-300">Sign out</button>
        </div>
      </aside>

      {/* Chat */}
      <main className="flex min-w-0 flex-1 flex-col bg-neutral-950">
        <header className="border-b border-neutral-800 px-4 py-3">
          <div className="font-medium">{activeThread ? threadLabel(activeThread) : "Select a project"}</div>
          <div className="text-xs text-neutral-500">
            {activeThread?.kind === "user_manager"
              ? "Messages here route through the team: Manager → Planner → Architect → Coder → QA"
              : activeThread ? "Direct chat with this agent" : "Create or pick a project to begin"}
          </div>
        </header>

        <div ref={scrollRef} className="flex-1 space-y-3 overflow-y-auto px-4 py-4">
          {list.map((m) => {
            const rs = roleStyle(m.sender);
            return (
              <div key={m.id} className="flex flex-col">
                <div className="mb-0.5 flex items-center gap-2">
                  <span className={`h-2 w-2 rounded-full ${rs.dot}`} />
                  <span className={`text-xs font-medium ${rs.text}`}>{rs.label}</span>
                  {m.receiver && m.receiver !== "user" && (
                    <span className="text-[10px] text-neutral-600">→ {m.receiver}</span>
                  )}
                  {m.is_streaming && <span className="text-[10px] text-neutral-500">▍ streaming</span>}
                </div>
                <div
                  className={`whitespace-pre-wrap break-words rounded-lg border px-3 py-2 text-[13px] leading-relaxed ${
                    m.sender === "user"
                      ? "border-sky-900/40 bg-sky-950/20"
                      : m.sender === "system"
                      ? "border-neutral-800 bg-neutral-900/40 text-neutral-400"
                      : "border-neutral-800 bg-neutral-900/60"
                  }`}
                >
                  {m.content || (m.is_streaming ? "…" : "")}
                </div>
              </div>
            );
          })}
          {!list.length && (
            <div className="mt-10 text-center text-sm text-neutral-600">
              {activeThread ? "No messages yet — say something below." : "No thread selected."}
            </div>
          )}
        </div>

        <div className="border-t border-neutral-800 p-3">
          <div className="flex items-end gap-2">
            <textarea
              value={composer}
              onChange={(e) => setComposer(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage(); }
              }}
              rows={1}
              placeholder={activeThread ? "Message the team…  (Enter to send, Shift+Enter for newline)" : "Pick a thread first"}
              disabled={!activeThread}
              className="max-h-32 min-h-[40px] flex-1 resize-none rounded-lg border border-neutral-700 bg-neutral-900 px-3 py-2 text-[13px] outline-none focus:border-violet-500 disabled:opacity-50"
            />
            <button
              onClick={sendMessage}
              disabled={!activeThread || !composer.trim() || status !== "open"}
              className="rounded-lg bg-violet-600 px-4 py-2 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-40"
              title={status !== "open" ? `socket ${status}` : undefined}
            >
              Send
            </button>
          </div>
        </div>
      </main>

      {/* Right panel */}
      <aside className="flex w-72 shrink-0 flex-col gap-4 overflow-y-auto border-l border-neutral-800 bg-neutral-900/40 p-3">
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
            <div className="rounded-md bg-neutral-900/60 p-2 text-xs">
              <div className="flex items-center gap-1.5">
                <span className={roleStyle(routing.from ?? "manager").text}>{routing.from ?? "—"}</span>
                <span className="text-neutral-600">→</span>
                <span className={roleStyle(routing.to ?? "system").text}>{routing.to ?? "done"}</span>
              </div>
              <div className="mt-1 flex items-center justify-between text-[11px] text-neutral-500">
                <span>hop {routing.hop_count}/{routing.max_hops}</span>
                <span
                  className={`rounded px-1.5 py-0.5 ${
                    routing.status === "halted" ? "bg-red-500/20 text-red-300"
                      : routing.status === "active" ? "bg-emerald-500/20 text-emerald-300"
                      : "bg-neutral-700/60 text-neutral-300"
                  }`}
                >
                  {routing.status}
                </span>
              </div>
              <div className="mt-1.5 h-1 w-full overflow-hidden rounded bg-neutral-800">
                <div
                  className={`h-full ${routing.status === "halted" ? "bg-red-400" : "bg-violet-400"}`}
                  style={{ width: `${Math.min(100, (routing.hop_count / Math.max(1, routing.max_hops)) * 100)}%` }}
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
    </div>
  );
}
