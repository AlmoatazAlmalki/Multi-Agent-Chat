"use client";

import { useState } from "react";

/**
 * Lightweight, dependency-free renderer for the markdown agents actually emit:
 * fenced code blocks, inline `code`, **bold**, headings, and bullet lists. Anything
 * fancier falls back to plain paragraphs. Kept small on purpose — no external parser.
 */

type Block = { type: "code"; lang: string; text: string } | { type: "text"; text: string };

function parseBlocks(src: string): Block[] {
  const blocks: Block[] = [];
  const re = /```([\w+-]*)\n?([\s\S]*?)```/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(src)) !== null) {
    if (m.index > last) blocks.push({ type: "text", text: src.slice(last, m.index) });
    blocks.push({ type: "code", lang: m[1] || "", text: m[2].replace(/\n$/, "") });
    last = re.lastIndex;
  }
  if (last < src.length) blocks.push({ type: "text", text: src.slice(last) });
  return blocks.length ? blocks : [{ type: "text", text: src }];
}

/** Inline formatting: **bold** and `code`. */
function inline(text: string, keyBase: string): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const tok = m[0];
    if (tok.startsWith("**")) {
      out.push(
        <strong key={`${keyBase}-b${i}`} className="font-semibold text-neutral-100">
          {tok.slice(2, -2)}
        </strong>
      );
    } else {
      out.push(
        <code key={`${keyBase}-c${i}`} className="rounded bg-neutral-800 px-1 py-0.5 font-mono text-[12px] text-violet-200">
          {tok.slice(1, -1)}
        </code>
      );
    }
    last = re.lastIndex;
    i++;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

function TextBlock({ text, keyBase }: { text: string; keyBase: string }) {
  const lines = text.replace(/\n{3,}/g, "\n\n").split("\n");
  const nodes: React.ReactNode[] = [];
  let bullets: string[] = [];

  const flush = () => {
    if (!bullets.length) return;
    const items = [...bullets];
    nodes.push(
      <ul key={`${keyBase}-ul${nodes.length}`} className="my-1 ml-4 list-disc space-y-0.5 marker:text-neutral-600">
        {items.map((b, i) => (
          <li key={i}>{inline(b, `${keyBase}-li${nodes.length}-${i}`)}</li>
        ))}
      </ul>
    );
    bullets = [];
  };

  lines.forEach((raw, idx) => {
    const line = raw.trimEnd();
    const bullet = line.match(/^\s*[-*]\s+(.*)$/);
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    if (bullet) {
      bullets.push(bullet[1]);
      return;
    }
    flush();
    if (!line.trim()) return;
    if (heading) {
      nodes.push(
        <div key={`${keyBase}-h${idx}`} className="mt-1 text-[13px] font-semibold text-neutral-100">
          {inline(heading[2], `${keyBase}-h${idx}`)}
        </div>
      );
    } else {
      nodes.push(
        <p key={`${keyBase}-p${idx}`} className="whitespace-pre-wrap break-words">
          {inline(line, `${keyBase}-p${idx}`)}
        </p>
      );
    }
  });
  flush();
  return <div className="space-y-1.5">{nodes}</div>;
}

function CodeBlock({ lang, text }: { lang: string; text: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard blocked — ignore */
    }
  };
  return (
    <div className="my-1.5 overflow-hidden rounded-lg border border-neutral-800 bg-neutral-950">
      <div className="flex items-center justify-between border-b border-neutral-800 bg-neutral-900/60 px-3 py-1">
        <span className="font-mono text-[10px] uppercase tracking-wide text-neutral-500">{lang || "code"}</span>
        <button
          onClick={copy}
          className="flex items-center gap-1 text-[10px] text-neutral-400 transition hover:text-neutral-100"
        >
          {copied ? (
            <>
              <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><path d="M20 6 9 17l-5-5" /></svg>
              Copied
            </>
          ) : (
            <>
              <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect x="9" y="9" width="13" height="13" rx="2" /><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" /></svg>
              Copy
            </>
          )}
        </button>
      </div>
      <pre className="overflow-x-auto px-3 py-2.5">
        <code className="font-mono text-[12px] leading-relaxed text-neutral-200">{text}</code>
      </pre>
    </div>
  );
}

export default function MessageBody({ content }: { content: string }) {
  const blocks = parseBlocks(content);
  return (
    <div className="text-[13px] leading-relaxed">
      {blocks.map((b, i) =>
        b.type === "code" ? (
          <CodeBlock key={i} lang={b.lang} text={b.text} />
        ) : (
          <TextBlock key={i} text={b.text} keyBase={`b${i}`} />
        )
      )}
    </div>
  );
}
