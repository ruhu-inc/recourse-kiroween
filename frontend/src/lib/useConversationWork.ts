import { useEffect, useRef, useState } from "react";
import { api, type ConversationRequest } from "./api";

const ACTIVE = new Set(["queued", "running", "paused"]);

// Poll only while a saved response is pending. Closing/changing the view stops
// browser reads, not the durable work; reopening discovers it from the server.
export function useConversationWork(
  matterId: string | null,
  onSettled: (id: string) => Promise<void>,
  intervalMs = 1500
) {
  const [snapshot, setSnapshot] = useState<{
    matterId: string | null; requests: ConversationRequest[];
  }>({ matterId: null, requests: [] });
  const [error, setError] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const selected = useRef(matterId);
  const settled = useRef(onSettled);
  const retry = useRef<{ matterId: string; message: string; id: string } | null>(null);
  selected.current = matterId;
  settled.current = onSettled;

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;
    setError(null);
    if (!matterId) return;
    const id = matterId;
    async function poll() {
      try {
        const requests = await api.conversationRequests(id);
        if (!active) return;
        failures = 0;
        setError(null);
        setSnapshot({ matterId: id, requests });
        if (requests.some((r) => r.state === "queued" || r.state === "running")) {
          timer = setTimeout(poll, intervalMs);
        } else {
          await settled.current(id);
        }
      } catch (e) {
        if (!active) return;
        failures += 1;
        setError(String(e));
        const backoff = Math.min(intervalMs * 2 ** Math.min(failures, 4), 15_000);
        timer = setTimeout(poll, backoff);
      }
    }
    void poll();
    return () => { active = false; if (timer) clearTimeout(timer); };
  }, [matterId, revision, intervalMs]);

  function refresh() { setRevision((r) => r + 1); }

  // `forMatter` lets the first message go to a matter created a moment ago,
  // before this hook has been re-rendered with it.
  async function submit(message: string, forMatter: string | null = matterId) {
    if (!forMatter) throw new Error("Open a matter before sending a message.");
    const id = forMatter;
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

  // Try again on a failed reply: the same message runs again, it is not sent twice.
  async function rerun(request: ConversationRequest, forMatter: string | null = matterId) {
    if (!forMatter) throw new Error("Open a matter before trying again.");
    const id = forMatter;
    try {
      const updated = await api.rerunReply(id, request.request_id, request.task_id);
      if (selected.current === id) {
        setSnapshot((s) => ({ matterId: id, requests: [updated,
          ...(s.matterId === id ? s.requests.filter((r) => r.request_id !== updated.request_id) : []),
        ] }));
      }
      return updated;
    } finally {
      if (selected.current === id) refresh();
    }
  }

  const requests = snapshot.matterId === matterId ? snapshot.requests : [];
  const pending = requests.find((r) => ACTIVE.has(r.state)) ?? null;
  async function control(action: "pause" | "resume" | "cancel") {
    if (!pending) return;
    await api.controlTask(pending.task_id, action);
    if (selected.current === matterId) refresh();
  }
  return { requests, pending, error, submit, rerun, control, refresh };
}
