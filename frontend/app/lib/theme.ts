// Tailwind color classes per agent role and per status. Kept as plain strings so the classes are
// statically present for Tailwind's scanner.
export const ROLE_STYLE: Record<string, { dot: string; text: string; label: string }> = {
  user: { dot: "bg-sky-400", text: "text-sky-300", label: "You" },
  manager: { dot: "bg-violet-400", text: "text-violet-300", label: "Manager" },
  planner: { dot: "bg-amber-400", text: "text-amber-300", label: "Planner" },
  architect: { dot: "bg-cyan-400", text: "text-cyan-300", label: "Architect" },
  coder: { dot: "bg-emerald-400", text: "text-emerald-300", label: "Coder" },
  qa: { dot: "bg-pink-400", text: "text-pink-300", label: "QA" },
  system: { dot: "bg-neutral-500", text: "text-neutral-400", label: "System" },
};

export function roleStyle(role: string) {
  return ROLE_STYLE[role] ?? ROLE_STYLE.system;
}

export const STATUS_STYLE: Record<string, string> = {
  idle: "bg-neutral-700/60 text-neutral-300",
  thinking: "bg-amber-500/20 text-amber-300",
  planning: "bg-amber-500/20 text-amber-300",
  coding: "bg-emerald-500/20 text-emerald-300",
  reviewing: "bg-pink-500/20 text-pink-300",
  testing: "bg-pink-500/20 text-pink-300",
  waiting: "bg-sky-500/20 text-sky-300",
  error: "bg-red-500/20 text-red-300",
};

export function statusStyle(status: string) {
  return STATUS_STYLE[status] ?? STATUS_STYLE.idle;
}
