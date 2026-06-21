"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { WS_BASE } from "../lib/config";
import type { Envelope } from "../lib/types";

export type SocketStatus = "connecting" | "open" | "closed";

/**
 * One multiplexed WebSocket for the whole app. Token goes in the query param (browsers can't set
 * headers on WebSocket). Survives React Strict Mode's double-invoke by ignoring the close of any
 * socket that has already been superseded (`wsRef.current !== ws`), and auto-reconnects with backoff.
 */
export function useSocket(token: string | null, onEvent: (e: Envelope) => void) {
  const wsRef = useRef<WebSocket | null>(null);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;
  const attemptRef = useRef(0);
  const reconnectTimer = useRef<number | null>(null);
  const [status, setStatus] = useState<SocketStatus>("closed");

  const connect = useCallback(() => {
    if (!token) return;
    setStatus("connecting");
    const ws = new WebSocket(`${WS_BASE}?token=${encodeURIComponent(token)}`);
    wsRef.current = ws;
    ws.onopen = () => {
      attemptRef.current = 0;
      setStatus("open");
    };
    ws.onmessage = (ev) => {
      try {
        onEventRef.current(JSON.parse(ev.data) as Envelope);
      } catch {
        /* ignore malformed frame */
      }
    };
    ws.onclose = (ev) => {
      if (wsRef.current !== ws) return; // superseded by a newer socket (Strict Mode / reconnect)
      setStatus("closed");
      if (ev.code === 4401) return; // auth rejected — don't spin reconnecting with a bad/expired token
      if (token) {
        const delay = Math.min(1000 * 2 ** attemptRef.current, 8000);
        attemptRef.current += 1;
        reconnectTimer.current = window.setTimeout(connect, delay);
      }
    };
    ws.onerror = () => ws.close();
  }, [token]);

  useEffect(() => {
    connect();
    return () => {
      if (reconnectTimer.current) window.clearTimeout(reconnectTimer.current); // no zombie reconnect
      const ws = wsRef.current;
      wsRef.current = null; // mark superseded so its onclose won't reconnect
      ws?.close();
    };
  }, [connect]);

  const send = useCallback((type: string, payload: Record<string, unknown>) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type, payload }));
    }
  }, []);

  return { status, send };
}
