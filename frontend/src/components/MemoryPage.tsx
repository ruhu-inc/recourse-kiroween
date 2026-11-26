import { useEffect, useRef, useState } from "react";
import { PageHeader } from "./PageHeader";
import { Brain } from "lucide-react";
import { api, type MatterItem, type MemoryClass, type MemoryItem, type MemoryList, type MemoryTombstone } from "../lib/api";
import { factLabel } from "../lib/factLabels";
import { matterTitle } from "../lib/matters";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";
import { useToast } from "./Toast";
import "../styles/ux-memory.css";

export interface MemoryPageApi {
  memories: (opts?: { matterId?: string; memoryClass?: MemoryClass; includeHistory?: boolean }) => Promise<MemoryList>;
  rememberPreference: (key: string, value: string) => Promise<MemoryItem>;
  correctMemory: (item: Pick<MemoryItem, "id" | "revision">, newValue: string) => Promise<MemoryItem>;
  disputeMemory: (id: string) => Promise<MemoryItem>;
  keepMemory: (id: string) => Promise<MemoryItem>;
  forgetMemory: (id: string) => Promise<MemoryTombstone>;
  setCrossSessionMemory: (enabled: boolean) => Promise<{ cross_session_preferences_enabled: boolean }>;
}

const CLASS_ORDER: MemoryClass[] = ["profile", "matter", "task", "professional_knowledge", "source"];
const CLASS_LABELS: Record<MemoryClass, string> = {
  profile: "About you",
  matter: "From your chats",
  task: "Ongoing tasks",
  professional_knowledge: "From professionals",
  source: "Sources",
};
const ORIGIN_LABELS: Record<string, string> = {
  user_assertion: "You told your agent",
  extracted: "Taken from your messages or documents",
  inferred: "Inferred by your agent",
  peer_claim: "Said by another agent",
  retrieval: "From a source",
  runtime: "Recorded while working",
  owner_publication: "Published by its owner",
};
const STATE_LABELS: Record<string, string> = {
  candidate: "Not confirmed", active: "In use", disputed: "Disputed",
  superseded: "Replaced", expired: "Expired", deleted: "Forgotten",
};
// Said in plain words. The backend's backup_expiry_note is for the record, not
// for this message: it names embeddings and storage soft-delete windows.
const TOMBSTONE_LABELS: Record<MemoryTombstone["status"], string> = {
  complete: "It is gone.",
  erased: "It has been erased.",
  excluded: "Your agent won't use it again. A minimal record is kept because a retention rule requires it.",
  backup_window: "Your agent won't use it again. Copies in our backups are removed automatically when those backups expire.",
};

function statusOf(e: unknown): number | null {
  return typeof e === "object" && e !== null && "status" in e && typeof (e as { status: unknown }).status === "number"
    ? (e as { status: number }).status : null;
}
const message = (e: unknown) => String(e).replace(/^Error: /, "");
// System keys (snake_case) get their fact label; a name the person typed is
// shown exactly as they typed it.
const label = (key: string | null) => !key ? "Note" : /^[a-z0-9_]+$/.test(key) ? factLabel(key) : key;

// What the personal agent remembers about the person, across chats, and the
// controls to correct, dispute, keep or forget each item.
export function MemoryPage({ client = api as MemoryPageApi, matters = [] }: {
  client?: MemoryPageApi;
  // The person's chats, so each memory can name the chat it came from.
  matters?: MatterItem[];
} = {}) {
  const notify = useToast();
  const [data, setData] = useState<MemoryList | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [editValue, setEditValue] = useState("");
  const [confirmForget, setConfirmForget] = useState<string | null>(null);
  const [newKey, setNewKey] = useState("");
  const [newValue, setNewValue] = useState("");
  const live = useRef(true);
  const [justSaved, setJustSaved] = useState<string | null>(null);

  async function load() {
    try {
      const result = await client.memories();
      if (live.current) { setData(result); setError(""); }
    } catch (e) { if (live.current) setError(message(e)); }
  }
  useEffect(() => {
    live.current = true;
    void load();
    return () => { live.current = false; };
  }, []);

  useEffect(() => {
    if (!justSaved) return;
    const row = document.getElementById(`memory-item-${justSaved}`);
    row?.scrollIntoView({ block: "center", behavior: "smooth" });
    setJustSaved(null);
  }, [justSaved, data]);

  // Name the chat a memory came from; a count only when it is used in several.
  function usedIn(ids: string[]): string {
    if (ids.length === 0) return "";
    if (ids.length > 1) return ` · used in ${ids.length} chats`;
    const chat = matters.find((m) => m.id === ids[0]);
    return chat ? ` · from “${matterTitle(chat)}”` : " · used in 1 chat";
  }

  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true); setError(""); setNotice("");
    try { await action(); }
    catch (e) { if (live.current) setError(message(e)); }
    finally { if (live.current) setBusy(false); }
  }

  const toggleCrossSession = (enabled: boolean) => run(async () => {
    const result = await client.setCrossSessionMemory(enabled);
    if (live.current) setData((d) => d ? { ...d, cross_session_preferences_enabled: result.cross_session_preferences_enabled } : d);
    notify({ tone: "success", message: enabled
      ? "Your agent will use what you tell it about yourself in every chat."
      : "Your agent will keep what you tell it about yourself to the chat where you said it." });
  });

  async function correct(item: MemoryItem) {
    if (busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await client.correctMemory(item, editValue.trim());
      notify({ tone: "success", message: `${label(item.key)} corrected.` });
      if (live.current) { setEditing(null); setEditValue(""); }
      await load();
    } catch (e) {
      if (!live.current) return;
      if (statusOf(e) === 412) {
        setEditing(null);
        await load();
        setNotice(`“${label(item.key)}” changed elsewhere since you opened it. The latest value is shown; correct it again if it is still wrong.`);
      } else setError(message(e));
    } finally { if (live.current) setBusy(false); }
  }

  const dispute = (item: MemoryItem) => run(async () => {
    await client.disputeMemory(item.id);
    notify({ tone: "info", message: `${label(item.key)} marked as wrong. Your agent will not rely on it until you decide.` });
    await load();
  });
  const keep = (item: MemoryItem) => run(async () => {
    await client.keepMemory(item.id);
    notify({ tone: "success", message: `${label(item.key)} kept.` });
    await load();
  });
  const forget = (item: MemoryItem) => run(async () => {
    const tombstone = await client.forgetMemory(item.id);
    if (live.current) setConfirmForget(null);
    notify({ tone: "success", title: `${label(item.key)} forgotten`,
      message: TOMBSTONE_LABELS[tombstone.status] ?? "It is gone." });
    await load();
  });
  const remember = () => run(async () => {
    const saved = await client.rememberPreference(newKey.trim(), newValue.trim());
    notify({ tone: "success", message: "Saved. Your agent will remember this." });
    if (live.current) { setNewKey(""); setNewValue(""); }
    await load();
    // The new note is listed at the top under "About you": bring it into view.
    if (live.current) setJustSaved(saved.id);
  });

  function renderItem(item: MemoryItem) {
    const current = item.state === "active" || item.state === "candidate";
    const deleted = item.state === "deleted";
    return (
      <li key={item.id} id={`memory-item-${item.id}`} className="memory-item">
        <div className="memory-item-head">
          <span className="memory-item-key">{label(item.key)}</span>
          <span className={item.state === "disputed" ? "badge badge-danger" : item.state === "active" ? "badge verified" : "badge neutral"}>
            {STATE_LABELS[item.state] ?? item.state}</span>
          {item.sensitivity !== "ordinary" && <span className="badge neutral">{item.sensitivity}</span>}
        </div>
        {editing === item.id ? (
          <form className="memory-edit" onSubmit={(e) => { e.preventDefault(); if (editValue.trim()) void correct(item); }}>
            <label className="field-label">Correct value
              <input value={editValue} maxLength={4000} autoFocus onChange={(e) => setEditValue(e.target.value)} />
            </label>
            <div className="builder-actions">
              <button className="primary" disabled={busy || !editValue.trim() || editValue.trim() === item.value}>Save correction</button>
              <button type="button" className="secondary" onClick={() => setEditing(null)}>Cancel</button>
            </div>
          </form>
        ) : <p className="memory-item-value">{deleted ? <span className="muted">Forgotten</span> : item.value}</p>}
        <p className="muted small">{ORIGIN_LABELS[item.origin] ?? item.origin.replaceAll("_", " ")}
          {usedIn(item.matters_using)}</p>
        {item.source_quote && <blockquote className="memory-quote">“{item.source_quote}”</blockquote>}
        {!deleted && editing !== item.id && (
          confirmForget === item.id ? (
            <div className="memory-confirm" role="alert">
              <p>Forget this? Your agent will stop using it. This cannot be undone.</p>
              <div className="builder-actions">
                <button className="secondary danger" disabled={busy} onClick={() => void forget(item)}>Forget</button>
                <button className="secondary" disabled={busy} onClick={() => setConfirmForget(null)}>Keep it</button>
              </div>
            </div>
          ) : (
            <div className="memory-actions">
              {current && item.memory_class !== "source" && <button className="link-btn" disabled={busy}
                onClick={() => { setEditing(item.id); setEditValue(item.value ?? ""); setConfirmForget(null); }}>Correct</button>}
              {item.state === "active" && <button className="link-btn" disabled={busy} onClick={() => void dispute(item)}>This is wrong</button>}
              {item.state === "disputed" && <button className="link-btn" disabled={busy} onClick={() => void keep(item)}>Keep</button>}
              {(current || item.state === "disputed") && <button className="link-btn" disabled={busy}
                onClick={() => setConfirmForget(item.id)}>Forget</button>}
            </div>
          )
        )}
      </li>
    );
  }

  const items = data?.items ?? [];
  const groups = CLASS_ORDER.map((memoryClass) => {
    const all = items.filter((i) => i.memory_class === memoryClass);
    return {
      memoryClass,
      current: all.filter((i) => i.state !== "superseded" && i.state !== "deleted" && i.state !== "expired"),
      history: all.filter((i) => i.state === "superseded" || i.state === "deleted" || i.state === "expired"),
    };
  }).filter((g) => g.current.length + g.history.length > 0);

  return (
    <div className="console">
    <PageHeader title="What your agent remembers">
      Your agent keeps track of what you tell it so you don't have to repeat yourself. Correct
      anything, mark it as wrong, or make it forget. Nothing here is shared without your approval.
    </PageHeader>
    <section className="console-step memory-page" aria-label="What your agent remembers">
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {!data && !error && <Skeleton label="Loading what your agent remembers" variant="lines" />}
      {data && <>
        <label className="team-permission memory-toggle">
          <input type="checkbox" checked={data.cross_session_preferences_enabled} disabled={busy}
            onChange={(e) => void toggleCrossSession(e.target.checked)} />
          Use what I tell you about myself across chats
        </label>
        {groups.length === 0 && <EmptyState icon={<Brain size={22} />} title="Nothing remembered yet">
          As you chat, confirmed facts and what you tell your agent about yourself appear here.
        </EmptyState>}
        {groups.map((g) => (
          <section key={g.memoryClass} className="memory-group" aria-labelledby={`memory-${g.memoryClass}`}>
            <h3 id={`memory-${g.memoryClass}`}>{CLASS_LABELS[g.memoryClass]}</h3>
            {g.current.length > 0
              ? <ul className="memory-list">{g.current.map(renderItem)}</ul>
              : <p className="muted small">Nothing in use.</p>}
            {g.history.length > 0 && <details className="memory-history">
              <summary>History ({g.history.length})</summary>
              <ul className="memory-list">{g.history.map(renderItem)}</ul>
            </details>}
          </section>
        ))}
        <form className="memory-add" onSubmit={(e) => { e.preventDefault(); if (newKey.trim() && newValue.trim()) void remember(); }}>
          <h3>Tell your agent something about yourself</h3>
          <div className="field-row">
            <label className="field-label">What it is about
              <input value={newKey} maxLength={128} placeholder="e.g. preferred contact time" onChange={(e) => setNewKey(e.target.value)} />
            </label>
            <label className="field-label">What to remember
              <input value={newValue} maxLength={4000} placeholder="e.g. weekday mornings" onChange={(e) => setNewValue(e.target.value)} />
            </label>
          </div>
          <button className="secondary" disabled={busy || !newKey.trim() || !newValue.trim()}>Remember this</button>
        </form>
      </>}
    </section>
    </div>
  );
}
