"use client";

import { useEffect, useState } from "react";
import Login from "./components/Login";
import Workspace from "./components/Workspace";
import type { User } from "./lib/types";

const STORE_KEY = "masp.auth";

export default function Page() {
  const [auth, setAuth] = useState<{ token: string; user: User } | null>(null);
  const [ready, setReady] = useState(false);

  // Restore session after mount (localStorage is client-only).
  useEffect(() => {
    try {
      const raw = localStorage.getItem(STORE_KEY);
      if (raw) setAuth(JSON.parse(raw));
    } catch {
      /* ignore */
    }
    setReady(true);
  }, []);

  function onAuth(token: string, user: User) {
    const next = { token, user };
    setAuth(next);
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify(next));
    } catch {
      /* ignore */
    }
  }

  function onLogout() {
    setAuth(null);
    try {
      localStorage.removeItem(STORE_KEY);
    } catch {
      /* ignore */
    }
  }

  if (!ready) return null;
  if (!auth) return <Login onAuth={onAuth} />;
  return <Workspace token={auth.token} user={auth.user} onLogout={onLogout} />;
}
