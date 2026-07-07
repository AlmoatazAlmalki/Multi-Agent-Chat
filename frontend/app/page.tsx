"use client";

import { useEffect, useState } from "react";
import Landing from "./components/Landing";
import Workspace from "./components/Workspace";
import { api } from "./lib/api";
import type { User } from "./lib/types";

const STORE_KEY = "masp.auth";

export default function Page() {
  const [auth, setAuth] = useState<{ token: string; user: User } | null>(null);
  const [ready, setReady] = useState(false);

  // Restore session after mount (localStorage is client-only), then VALIDATE the token.
  // A stored-but-expired JWT used to slip through here: the workspace mounted, every request
  // 401'd, the errors were swallowed, and projects looked "lost". Verify with /auth/me first.
  useEffect(() => {
    let cancelled = false;

    // Social login lands back here as /?token=<jwt>&login_via=github|google. Claim it, scrub the
    // URL immediately (token must not linger in history), and validate via /auth/me.
    const params = new URLSearchParams(window.location.search);
    const oauthToken = params.get("token");
    if (oauthToken) {
      window.history.replaceState({}, "", window.location.pathname);
      api
        .me(oauthToken)
        .then((user) => {
          if (cancelled) return;
          const next = { token: oauthToken, user };
          setAuth(next);
          try { localStorage.setItem(STORE_KEY, JSON.stringify(next)); } catch { /* ignore */ }
        })
        .catch(() => { /* invalid token — fall through to the landing page */ })
        .finally(() => { if (!cancelled) setReady(true); });
      return () => { cancelled = true; };
    }

    let raw: string | null = null;
    try {
      raw = localStorage.getItem(STORE_KEY);
    } catch {
      /* ignore */
    }
    if (!raw) {
      setReady(true);
      return;
    }
    let stored: { token: string; user: User };
    try {
      stored = JSON.parse(raw);
    } catch {
      try { localStorage.removeItem(STORE_KEY); } catch { /* ignore */ }
      setReady(true);
      return;
    }
    api
      .me(stored.token)
      .then((user) => {
        if (cancelled) return;
        setAuth({ token: stored.token, user });
      })
      .catch(() => {
        // Expired or invalid token — drop it and fall through to the login screen.
        if (cancelled) return;
        try { localStorage.removeItem(STORE_KEY); } catch { /* ignore */ }
        setAuth(null);
      })
      .finally(() => {
        if (!cancelled) setReady(true);
      });
    return () => { cancelled = true; };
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
  if (!auth) return <Landing onAuth={onAuth} />;
  return <Workspace token={auth.token} user={auth.user} onLogout={onLogout} />;
}
