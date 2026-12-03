import { useEffect, useRef, useState } from "react";
import { PageHeader } from "./PageHeader";
import { Brain } from "lucide-react";
import { useT } from "../i18n/i18n";
import { api, type MatterItem, type MemoryClass, type MemoryItem, type MemoryList, type MemoryTombstone } from "../lib/api";
import { friendlyError } from "../lib/errors";
import { factLabel, factValue } from "../lib/factLabels";
import { factIdentity } from "../lib/factGroups";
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

// The same detail noted more than once in a chat ("Contract type: tenancy
// agreement" twice) is listed once; forgetting, disputing or keeping it
// covers every copy. New repeats are no longer saved; this merges old ones.
function mergeMemoryRepeats(items: MemoryItem[]): { item: MemoryItem; repeats: MemoryItem[] }[] {
  const merged = new Map<string, { item: MemoryItem; repeats: MemoryItem[] }>();
  for (const item of items) {
    const id = item.key && item.value !== null
      ? `${item.memory_class}|${item.inquiry_id ?? ""}|${item.state}|${factIdentity({ key: item.key, value: item.value })}`
      : item.id;
    const seen = merged.get(id);
    if (seen) seen.repeats.push(item); else merged.set(id, { item, repeats: [] });
  }
  return Array.from(merged.values());
}

function statusOf(e: unknown): number | null {
  return typeof e === "object" && e !== null && "status" in e && typeof (e as { status: unknown }).status === "number"
    ? (e as { status: number }).status : null;
}

// What the personal agent remembers about the person, across chats, and the
// controls to correct, dispute, keep or forget each item.
export function MemoryPage({ client = api as MemoryPageApi, matters = [] }: {
  client?: MemoryPageApi;
  // The person's chats, so each memory can name the chat it came from.
  matters?: MatterItem[];
} = {}) {
  const t = useT();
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

  const classLabels: Record<MemoryClass, string> = {
    profile: t("memory.classes.profile"),
    matter: t("memory.classes.matter"),
    task: t("memory.classes.task"),
    professional_knowledge: t("memory.classes.professional_knowledge"),
    source: t("memory.classes.source"),
  };
  const originLabels: Record<string, string> = {
    user_assertion: t("memory.origins.user_assertion"),
    extracted: t("memory.origins.extracted"),
    inferred: t("memory.origins.inferred"),
    peer_claim: t("memory.origins.peer_claim"),
    retrieval: t("memory.origins.retrieval"),
    runtime: t("memory.origins.runtime"),
    owner_publication: t("memory.origins.owner_publication"),
  };
  const stateLabels: Record<string, string> = {
    candidate: t("memory.states.candidate"),
    active: t("memory.states.active"),
    disputed: t("memory.states.disputed"),
    superseded: t("memory.states.superseded"),
    expired: t("memory.states.expired"),
    deleted: t("memory.states.deleted"),
  };
  const tombstoneLabels: Record<MemoryTombstone["status"], string> = {
    complete: t("memory.tombstones.complete"),
    erased: t("memory.tombstones.erased"),
    excluded: t("memory.tombstones.excluded"),
    backup_window: t("memory.tombstones.backup_window"),
  };
  // System keys (snake_case) get their fact label; a name the person typed is
  // shown exactly as they typed it.
  const label = (key: string | null) => !key ? t("memory.noteDefault") : /^[a-z0-9_]+$/.test(key) ? factLabel(key) : key;

  async function load() {
    try {
      const result = await client.memories();
      if (live.current) { setData(result); setError(""); }
    } catch (e) { if (live.current) setError(friendlyError(e)); }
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
    if (ids.length > 1) return ` · ${t("memory.usedInMany", { count: ids.length })}`;
    const chat = matters.find((m) => m.id === ids[0]);
    return chat ? ` · ${t("memory.fromChat", { title: matterTitle(chat) })}` : ` · ${t("memory.usedInOne")}`;
  }

  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true); setError(""); setNotice("");
    try { await action(); }
    catch (e) { if (live.current) setError(friendlyError(e)); }
    finally { if (live.current) setBusy(false); }
  }

  const toggleCrossSession = (enabled: boolean) => run(async () => {
    const result = await client.setCrossSessionMemory(enabled);
    if (live.current) setData((d) => d ? { ...d, cross_session_preferences_enabled: result.cross_session_preferences_enabled } : d);
    notify({ tone: "success", message: enabled
      ? t("memory.crossSessionOn")
      : t("memory.crossSessionOff") });
  });

  async function correct(item: MemoryItem) {
    if (busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await client.correctMemory(item, editValue.trim());
      notify({ tone: "success", message: t("memory.correctedToast", { field: label(item.key) }) });
      if (live.current) { setEditing(null); setEditValue(""); }
      await load();
    } catch (e) {
      if (!live.current) return;
      if (statusOf(e) === 412) {
        setEditing(null);
        await load();
        setNotice(t("memory.conflictNotice", { field: label(item.key) }));
      } else setError(friendlyError(e));
    } finally { if (live.current) setBusy(false); }
  }

  // Copies of a merged item (see mergeMemoryRepeats), answered with it.
  const repeatsOf = new Map<string, MemoryItem[]>();
  const dispute = (item: MemoryItem) => run(async () => {
    for (const x of [item, ...(repeatsOf.get(item.id) ?? [])]) await client.disputeMemory(x.id);
    notify({ tone: "info", message: t("memory.disputedToast", { field: label(item.key) }) });
    await load();
  });
  const keep = (item: MemoryItem) => run(async () => {
    for (const x of [item, ...(repeatsOf.get(item.id) ?? [])]) await client.keepMemory(x.id);
    notify({ tone: "success", message: t("memory.keptToast", { field: label(item.key) }) });
    await load();
  });
  const forget = (item: MemoryItem) => run(async () => {
    for (const x of repeatsOf.get(item.id) ?? []) await client.forgetMemory(x.id);
    const tombstone = await client.forgetMemory(item.id);
    if (live.current) setConfirmForget(null);
    notify({ tone: "success", title: t("memory.forgottenTitle", { field: label(item.key) }),
      message: tombstoneLabels[tombstone.status] ?? t("memory.tombstones.complete") });
    await load();
  });
  const remember = () => run(async () => {
    const saved = await client.rememberPreference(newKey.trim(), newValue.trim());
    notify({ tone: "success", message: t("memory.savedToast") });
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
            {stateLabels[item.state] ?? item.state}</span>
          {item.sensitivity !== "ordinary" && <span className="badge neutral">{item.sensitivity}</span>}
        </div>
        {editing === item.id ? (
          <form className="memory-edit" onSubmit={(e) => { e.preventDefault(); if (editValue.trim()) void correct(item); }}>
            <label className="field-label">{t("memory.correctValue")}
              <input value={editValue} maxLength={4000} dir="auto" autoFocus onChange={(e) => setEditValue(e.target.value)} />
            </label>
            <div className="builder-actions">
              <button className="primary" disabled={busy || !editValue.trim() || editValue.trim() === item.value}>{t("memory.saveCorrection")}</button>
              <button type="button" className="secondary" onClick={() => setEditing(null)}>{t("memory.cancel")}</button>
            </div>
          </form>
        ) : <p className="memory-item-value" dir="auto">{deleted ? <span className="muted">{t("memory.forgotten")}</span> : item.fact_id && item.value ? factValue(item.value) : item.value}</p>}
        <p className="muted small">{originLabels[item.origin] ?? item.origin.replaceAll("_", " ")}
          {usedIn(item.matters_using)}</p>
        {item.source_quote && <blockquote className="memory-quote" dir="auto">“{item.source_quote}”</blockquote>}
        {!deleted && editing !== item.id && (
          confirmForget === item.id ? (
            <div className="memory-confirm" role="alert">
              <p>{t("memory.forgetConfirm")}</p>
              <div className="builder-actions">
                <button className="secondary danger" disabled={busy} onClick={() => void forget(item)}>{t("memory.forget")}</button>
                <button className="secondary" disabled={busy} onClick={() => setConfirmForget(null)}>{t("memory.keepIt")}</button>
              </div>
            </div>
          ) : (
            <div className="memory-actions">
              {current && item.memory_class !== "source" && <button className="link-btn" disabled={busy}
                onClick={() => { setEditing(item.id); setEditValue(item.value ?? ""); setConfirmForget(null); }}>{t("memory.correct")}</button>}
              {item.state === "active" && <button className="link-btn" disabled={busy} onClick={() => void dispute(item)}>{t("memory.thisIsWrong")}</button>}
              {item.state === "disputed" && <button className="link-btn" disabled={busy} onClick={() => void keep(item)}>{t("memory.keep")}</button>}
              {(current || item.state === "disputed") && <button className="link-btn" disabled={busy}
                onClick={() => setConfirmForget(item.id)}>{t("memory.forget")}</button>}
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
      current: mergeMemoryRepeats(all.filter((i) => i.state !== "superseded" && i.state !== "deleted" && i.state !== "expired"))
        .map(({ item, repeats }) => { repeatsOf.set(item.id, repeats); return item; }),
      history: all.filter((i) => i.state === "superseded" || i.state === "deleted" || i.state === "expired"),
    };
  }).filter((g) => g.current.length + g.history.length > 0);

  return (
    <div className="console">
    <PageHeader title={t("memory.title")}>
      {t("memory.subtitle")}
    </PageHeader>
    <section className="console-step memory-page" aria-label={t("memory.title")}>
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {!data && !error && <Skeleton label={t("memory.loading")} variant="lines" />}
      {data && <>
        <label className="team-permission memory-toggle">
          <input type="checkbox" checked={data.cross_session_preferences_enabled} disabled={busy}
            onChange={(e) => void toggleCrossSession(e.target.checked)} />
          {t("memory.crossSessionToggle")}
        </label>
        {groups.length === 0 && <EmptyState icon={<Brain size={22} />} title={t("memory.emptyTitle")}>
          {t("memory.emptyBody")}
        </EmptyState>}
        {groups.map((g) => (
          <section key={g.memoryClass} className="memory-group" aria-labelledby={`memory-${g.memoryClass}`}>
            <h3 id={`memory-${g.memoryClass}`}>{classLabels[g.memoryClass]}</h3>
            {g.current.length > 0
              ? <ul className="memory-list">{g.current.map(renderItem)}</ul>
              : <p className="muted small">{t("memory.nothingInUse")}</p>}
            {g.history.length > 0 && <details className="memory-history">
              <summary>{t("memory.historyCount", { count: g.history.length })}</summary>
              <ul className="memory-list">{g.history.map(renderItem)}</ul>
            </details>}
          </section>
        ))}
        <form className="memory-add" onSubmit={(e) => { e.preventDefault(); if (newKey.trim() && newValue.trim()) void remember(); }}>
          <h3>{t("memory.addTitle")}</h3>
          <div className="field-row">
            <label className="field-label">{t("memory.addKeyLabel")}
              <input value={newKey} maxLength={128} dir="auto" placeholder={t("memory.addKeyPlaceholder")} onChange={(e) => setNewKey(e.target.value)} />
            </label>
            <label className="field-label">{t("memory.addValueLabel")}
              <input value={newValue} maxLength={4000} dir="auto" placeholder={t("memory.addValuePlaceholder")} onChange={(e) => setNewValue(e.target.value)} />
            </label>
          </div>
          <button className="secondary" disabled={busy || !newKey.trim() || !newValue.trim()}>{t("memory.rememberThis")}</button>
        </form>
      </>}
    </section>
    </div>
  );
}
