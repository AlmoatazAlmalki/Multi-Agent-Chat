"use client";

import { useEffect, useState } from "react";
import { API_BASE } from "../lib/config";

/** Fixed top navigation for the pre-login landing. Glass intensifies once the page scrolls. */
export default function Navbar() {
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <header
      className={`fixed inset-x-0 top-0 z-50 transition-all duration-300 ${
        scrolled ? "glass-strong border-b border-white/10 py-2.5" : "border-b border-transparent py-4"
      }`}
    >
      <nav className="mx-auto flex w-full max-w-6xl items-center gap-4 px-6">
        <a href="#top" className="flex items-center gap-2">
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-gradient-to-br from-violet-500 to-indigo-600 text-sm font-black text-white shadow-lg shadow-violet-600/30">
            C
          </span>
          <span className="text-sm font-semibold tracking-tight">Cortex AI</span>
        </a>

        <div className="ml-auto hidden items-center gap-6 text-sm text-muted-foreground sm:flex">
          <a href="#preview" className="transition-colors hover:text-foreground">Preview</a>
          <a href="#about" className="transition-colors hover:text-foreground">About</a>
          <a href="#login" className="transition-colors hover:text-foreground">Sign in</a>
        </div>

        <a
          href={`${API_BASE}/auth/github/login`}
          className="ml-auto rounded-lg bg-gradient-to-r from-violet-600 to-indigo-600 px-4 py-1.5 text-sm font-medium text-white shadow-lg shadow-violet-600/25 transition hover:scale-[1.03] hover:shadow-violet-500/40 sm:ml-0"
        >
          Get started
        </a>
      </nav>
    </header>
  );
}
