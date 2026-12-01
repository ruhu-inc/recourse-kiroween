// The web app's useConversationWork, on the device: poll a matter's saved
// requests every 1.5 seconds only while one is queued or running, and stop
// when none is. Leaving the screen stops the reads, not the durable work;
// coming back (or returning to the app) discovers it from the server.
import { useEffect, useRef, useState } from "react";
import { AppState } from "react-native";
import { api, type ConversationRequest } from "@recourse/core/api";

const ACTIVE = new Set(["queued", "running", "paused"]);

export function useConversationWork(
  matterId: string,
  onSettled: (id: string) => Promise<void>,
  intervalMs = 1500,
) {
  const [snapshot, setSnapshot] = useState<{ matterId: string | null; requests: ConversationRequest[] }>(
    { matterId: null, requests: [] });
  const [error, setError] = useState<unknown>(null);
  const [revision, setRevision] = useState(0);
  const selected = useRef(matterId);
  const settled = useRef(onSettled);
  const retry = useRef<{ matterId: string; message: string; id: string } | null>(null);
  selected.current = matterId;
  settled.current = onSettled;

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    setError(null);
    const id = matterId;
    async function poll() {
      try {
        const requests = await api.conversationRequests(id);
        if (!active) return;
        setSnapshot({ matterId: id, requests });
        if (requests.some((r) => r.state === "queued" || r.state === "running")) {
          // In the background the OS may suspend timers anyway; poll again on return.
          if (AppState.currentState === "active") timer = setTimeout(poll, intervalMs);
        } else {
          await settled.current(id);
        }
      } catch (e) {
        if (active) setError(e);
      }
    }
    void poll();
    return () => { active = false; if (timer) clearTimeout(timer); };
  }, [matterId, revision, intervalMs]);

  // Back in the foreground: look again (a reply may have finished meanwhile).
  useEffect(() => {
    const sub = AppState.addEventListener("change", (state) => {
      if (state === "active") setRevision((r) => r + 1);
    });
    return () => sub.remove();
  }, []);

  function refresh() { setRevision((r) => r + 1); }

  async function submit(message: string) {
    const id = matterId;
    if (!retry.current || retry.current.matterId !== id || retry.current.message !== message) {
      retry.current = { matterId: id, message, id: crypto.randomUUID() };
    }
    const key = retry.current.id;
    try {
      const request = await api.ask(id, message, key);
      if (retry.current?.id === key) retry.current = null;
      if (selected.current === id) {
        setSnapshot((s) => ({ matterId: id, requests: [request,
          ...(s.matterId === id ? s.requests.filter((r) => r.request_id !== request.request_id) : []),
        ] }));
      }
      return request;
    } finally {
      // Also discover an accepted request when the HTTP response was lost.
      if (selected.current === id) refresh();
    }
  }

  const requests = snapshot.matterId === matterId ? snapshot.requests : [];
  const pending = requests.find((r) => ACTIVE.has(r.state)) ?? null;
  const latest = requests[0] ?? null;
  async function control(action: "pause" | "resume" | "cancel") {
    if (!pending) return;
    await api.controlTask(pending.task_id, action);
    if (selected.current === matterId) refresh();
  }
  return { requests, pending, latest, error, submit, control, refresh };
}
