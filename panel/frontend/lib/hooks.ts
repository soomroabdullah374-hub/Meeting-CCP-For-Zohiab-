"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, get } from "./api";
import { applyEvent, type LiveState } from "./live";
import type { Line, MeetingDetail, Note } from "./types";

export function useApi<T>(path: string | null, everyMs = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const latest = useRef(0);

  const reload = useCallback(async () => {
    if (path === null) return;
    const turn = ++latest.current;
    try {
      const body = await get<T>(path);
      if (turn === latest.current) {
        setData(body);
        setError(null);
      }
    } catch (e) {
      if (turn === latest.current) setError(e as ApiError);
    }
  }, [path]);

  useEffect(() => {
    void reload();
    if (!everyMs) return;
    const timer = setInterval(() => document.visibilityState === "visible" && void reload(), everyMs);
    return () => clearInterval(timer);
  }, [reload, everyMs]);

  return { data, error, reload, setData };
}

/** Runs one action at a time and keeps its error for the page to show. */
export function useAction() {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const run = useCallback(async (name: string, work: () => Promise<unknown>) => {
    setBusy(name);
    setError(null);
    try {
      await work();
      return true;
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, String(e)));
      return false;
    } finally {
      setBusy("");
    }
  }, []);
  return { busy, error, run, clear: () => setError(null) };
}

/** A meeting that keeps itself current: loaded once, then changed by the socket's messages. */
export function useMeeting(id: number) {
  const [state, setState] = useState<LiveState>({ meeting: null, lines: [], notes: [], error: "" });
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [connected, setConnected] = useState(true);
  const over = state.meeting?.status === "ended" || state.meeting?.status === "failed";

  const load = useCallback(async () => {
    try {
      const [meeting, notes, lines] = await Promise.all([
        get<MeetingDetail>(`meetings/${id}`),
        get<Note[]>(`meetings/${id}/notes`),
        get<Line[]>(`meetings/${id}/transcript`),
      ]);
      setState((s) => ({ ...s, meeting, notes, lines }));
      setFailure(null);
    } catch (e) {
      setFailure(e as ApiError);
    }
  }, [id]);

  useEffect(() => {
    let socket: WebSocket | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let wait = 1000;
    let closed = false;
    const open = () => {
      socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/meetings/${id}`);
      socket.onopen = () => {
        wait = 1000;
        setConnected(true);
        void load(); // what happened while we were not connected
      };
      socket.onmessage = (message) => {
        const event = JSON.parse(message.data);
        setState((s) => applyEvent(s, event));
      };
      socket.onclose = (event) => {
        if (closed || event.code === 4404) return;
        setConnected(false);
        timer = setTimeout(open, wait);
        wait = Math.min(wait * 2, 15_000);
      };
    };
    void load();
    open();
    return () => {
      closed = true;
      clearTimeout(timer);
      socket?.close();
    };
  }, [id, load]);

  return { ...state, failure, connected, over, load, clearError: () => setState((s) => ({ ...s, error: "" })) };
}
