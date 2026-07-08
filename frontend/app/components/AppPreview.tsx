"use client";

import { useEffect, useState } from "react";

/**
 * Animated product preview for the landing page: a glass "app window" that loops a scripted
 * conversation — user request → Manager → Planner → Coder → QA approve → GitHub commit —
 * so visitors see exactly what the workspace does before signing up. Self-contained, no deps.
 */

type Step = {
  from: "user" | "manager" | "planner" | "coder" | "qa" | "system";
  text: string;
  code?: string;
};

const SCRIPT: Step[] = [
  { from: "user", text: "Build me a landing page for my coffee shop ☕" },
  { from: "manager", text: "Got it — routing this through the team. Planner first." },
  { from: "planner", text: "Plan: 1) hero with the brand 2) menu grid 3) location + hours. Handing to the Architect." },
  { from: "coder", text: "Core section wired per the design:", code: "export function Hero() {\n  return <section className=\"hero\">\n    <h1>Roast &amp; Co.</h1>\n  </section>;\n}" },
  { from: "qa", text: "Review: structure and responsiveness look correct.\nVerdict: APPROVE ✓" },
  { from: "system", text: "✓ Commit recorded → github.com/you/coffee-shop" },
];

const ROLE: Record<Step["from"], { label: string; dot: string; text: string }> = {
  user: { label: "You", dot: "bg-sky-400", text: "text-sky-300" },
  manager: { label: "Manager", dot: "bg-violet-400", text: "text-violet-300" },
  planner: { label: "Planner", dot: "bg-amber-400", text: "text-amber-300" },
  coder: { label: "Coder", dot: "bg-emerald-400", text: "text-emerald-300" },
  qa: { label: "QA", dot: "bg-pink-400", text: "text-pink-300" },
  system: { label: "System", dot: "bg-neutral-500", text: "text-neutral-400" },
};

// Right-rail agent statuses per visible step (index = number of messages shown - 1).
const STATUSES: Record<string, string>[] = [
  { manager: "thinking" },
  { planner: "planning" },
  { coder: "coding" },
  { qa: "reviewing" },
  {},
  {},
];

const AGENTS = ["manager", "planner", "architect", "coder", "qa"] as const;
const AGENT_DOT: Record<string, string> = {
  manager: "bg-violet-400", planner: "bg-amber-400", architect: "bg-cyan-400",
  coder: "bg-emerald-400", qa: "bg-pink-400",
};

function Dots() {
  return (
    <span className="inline-flex items-center gap-1">
      <span className="h-1 w-1 animate-bounce rounded-full bg-current [animation-delay:-0.3s]" />
      <span className="h-1 w-1 animate-bounce rounded-full bg-current [animation-delay:-0.15s]" />
      <span className="h-1 w-1 animate-bounce rounded-full bg-current" />
    </span>
  );
}

export default function AppPreview() {
  const [step, setStep] = useState(0);

  useEffect(() => {
    const id = setInterval(() => {
      setStep((s) => (s + 1) % (SCRIPT.length + 2)); // +2 = hold on the finished state before looping
    }, 2100);
    return () => clearInterval(id);
  }, []);

  const shown = SCRIPT.slice(0, Math.min(step + 1, SCRIPT.length));
  const nextSender = step + 1 < SCRIPT.length ? SCRIPT[step + 1].from : null;
  const statuses = STATUSES[Math.min(step, STATUSES.length - 1)] ?? {};

  return (
    <div className="glass-strong overflow-hidden rounded-3xl shadow-2xl shadow-black/50">
      {/* Window chrome */}
      <div className="flex items-center gap-2 border-b border-white/10 px-4 py-2.5">
        <span className="h-2.5 w-2.5 rounded-full bg-red-400/80" />
        <span className="h-2.5 w-2.5 rounded-full bg-amber-400/80" />
        <span className="h-2.5 w-2.5 rounded-full bg-emerald-400/80" />
        <div className="mx-auto flex items-center gap-1.5 rounded-md bg-white/5 px-3 py-1 text-[10px] text-neutral-400">
          <svg width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><rect x="4" y="10" width="16" height="10" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/></svg>
          cortex-ai-sandy.vercel.app
        </div>
      </div>

      <div className="flex h-[380px]">
        {/* Mini sidebar */}
        <div className="hidden w-36 shrink-0 flex-col border-r border-white/10 bg-white/[0.02] p-2.5 sm:flex">
          <div className="mb-2 text-[9px] uppercase tracking-wider text-neutral-500">Projects</div>
          <div className="rounded-lg bg-violet-500/15 px-2 py-1.5 text-[11px] text-violet-200">coffee-shop</div>
          <div className="px-2 py-1.5 text-[11px] text-neutral-500">portfolio-site</div>
          <div className="mb-2 mt-3 text-[9px] uppercase tracking-wider text-neutral-500">Threads</div>
          <div className="rounded-lg bg-white/5 px-2 py-1.5 text-[11px] text-neutral-300">Main · team chat</div>
          <div className="px-2 py-1.5 text-[11px] text-neutral-500">Coder room</div>
        </div>

        {/* Chat */}
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex-1 space-y-2.5 overflow-hidden px-4 py-3">
            {shown.map((m, i) => {
              const r = ROLE[m.from];
              if (m.from === "system") {
                return (
                  <div key={i} className="msg-in flex justify-center">
                    <div className="glass rounded-full px-3 py-1 text-[10px] text-emerald-300">{m.text}</div>
                  </div>
                );
              }
              const isUser = m.from === "user";
              return (
                <div key={i} className={`msg-in flex gap-2 ${isUser ? "flex-row-reverse" : ""}`}>
                  <span className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[9px] font-bold text-neutral-950 ${r.dot}`}>
                    {r.label[0]}
                  </span>
                  <div className={`max-w-[80%] ${isUser ? "text-right" : ""}`}>
                    <div className={`mb-0.5 text-[9px] font-medium ${r.text}`}>{r.label}</div>
                    <div className={`rounded-xl border px-2.5 py-1.5 text-left text-[11px] leading-relaxed ${
                      isUser ? "rounded-tr-sm border-sky-400/20 bg-sky-500/10" : "rounded-tl-sm border-white/10 bg-white/[0.06]"
                    }`}>
                      <span className="whitespace-pre-wrap">{m.text}</span>
                      {m.code && (
                        <pre className="mt-1.5 overflow-hidden rounded-lg border border-white/10 bg-black/50 p-2 font-mono text-[9px] leading-relaxed text-emerald-200">{m.code}</pre>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
            {nextSender && nextSender !== "system" && (
              <div className="msg-in flex gap-2">
                <span className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[9px] font-bold text-neutral-950 ${ROLE[nextSender].dot}`}>
                  {ROLE[nextSender].label[0]}
                </span>
                <div className={`rounded-xl rounded-tl-sm border border-white/10 bg-white/[0.06] px-3 py-2 ${ROLE[nextSender].text}`}>
                  <Dots />
                </div>
              </div>
            )}
          </div>
          {/* Composer */}
          <div className="border-t border-white/10 p-2.5">
            <div className="glass flex items-center gap-2 rounded-xl px-3 py-1.5">
              <span className="flex-1 text-[11px] text-neutral-500">Message the team…</span>
              <span className="rounded-lg bg-gradient-to-r from-violet-600 to-indigo-600 px-2.5 py-1 text-[10px] font-medium text-white">Send</span>
            </div>
          </div>
        </div>

        {/* Mini agents rail */}
        <div className="hidden w-40 shrink-0 flex-col gap-1.5 border-l border-white/10 bg-white/[0.02] p-2.5 md:flex">
          <div className="mb-1 text-[9px] uppercase tracking-wider text-neutral-500">Agents</div>
          {AGENTS.map((a) => {
            const st = statuses[a];
            return (
              <div key={a} className="flex items-center justify-between rounded-lg bg-white/[0.04] px-2 py-1.5">
                <span className="flex items-center gap-1.5">
                  <span className={`h-1.5 w-1.5 rounded-full ${AGENT_DOT[a]} ${st ? "animate-pulse" : ""}`} />
                  <span className="text-[10px] capitalize text-neutral-300">{a}</span>
                </span>
                <span className={`rounded px-1 py-0.5 text-[8px] ${st ? "bg-amber-500/20 text-amber-300" : "bg-white/5 text-neutral-500"}`}>
                  {st ?? "idle"}
                </span>
              </div>
            );
          })}
          <div className="mb-1 mt-2 text-[9px] uppercase tracking-wider text-neutral-500">Routing</div>
          <div className="rounded-lg bg-white/[0.04] p-2">
            <div className="h-1 w-full overflow-hidden rounded bg-white/10">
              <div
                className="h-full bg-gradient-to-r from-violet-400 to-indigo-400 transition-all duration-700 ease-out"
                style={{ width: `${Math.min(100, (Math.min(step, SCRIPT.length - 1) / (SCRIPT.length - 1)) * 100)}%` }}
              />
            </div>
            <div className="mt-1 text-[9px] text-neutral-500">
              {step >= SCRIPT.length - 1 ? "completed ✓" : `hop ${Math.min(step + 1, 4)}/4`}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
