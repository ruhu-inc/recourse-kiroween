import { useEffect, useRef, useState } from "react";
import { Download, Trash2 } from "lucide-react";
import { api, type MatterDeletionStatus, type MatterExport, type MatterMemorySettings } from "../lib/api";
import { useToast } from "./Toast";
import "../styles/ux-memory.css";

export interface MatterManageApi {
  exportMatter: (matterId: string) => Promise<MatterExport>;
  matterExports: (matterId: string) => Promise<{ exports: MatterExport[] }>;
  matterExport: (matterId: string, exportId: string) => Promise<MatterExport>;
  setMatterMemory: (matterId: string, exclude: boolean) => Promise<MatterMemorySettings>;
  // The chat's current choice; optional so older clients still work.
  matterMemory?: (matterId: string) => Promise<MatterMemorySettings>;
  deleteMatter: (matterId: string) => Promise<MatterDeletionStatus>;
}

export interface MatterManageProps {
  matterId: string;
  matterTitle?: string;
  onDeleted: (status: MatterDeletionStatus) => void;
  client?: MatterManageApi;
  // Saves a file on this device; injectable for tests.
  saveFile?: (name: string, contents: string) => void;
}

const EXPORT_STATES: Record<MatterExport["state"], string> = {
  preparing: "Preparing", ready: "Ready", stale: "Out of date", failed: "Failed",
};

function statusOf(e: unknown): number | null {
  return typeof e === "object" && e !== null && "status" in e && typeof (e as { status: unknown }).status === "number"
    ? (e as { status: number }).status : null;
}
const message = (e: unknown) => String(e).replace(/^Error: /, "");
const when = (iso: string | null) => iso
  ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })
  : "—";

function downloadJson(name: string, contents: string) {
  const url = URL.createObjectURL(new Blob([contents], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

// Matter Inspector panel: take a copy of the chat, keep it out of long-term
// memory, or delete it for good.
export function MatterManage({
  matterId,
  matterTitle,
  onDeleted,
  client = api as MatterManageApi,
  saveFile = downloadJson,
}: MatterManageProps) {
  const notify = useToast();
  const [exports, setExports] = useState<MatterExport[] | null>(null);
  const [memory, setMemory] = useState<MatterMemorySettings | null>(null);
  const [confirmText, setConfirmText] = useState("");
  const [deletion, setDeletion] = useState<MatterDeletionStatus | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const live = useRef(true);

  async function loadExports() {
    try {
      const result = await client.matterExports(matterId);
      if (live.current) setExports(result.exports);
    } catch (e) { if (live.current) { setExports([]); setError(message(e)); } }
  }
  useEffect(() => {
    live.current = true;
    void loadExports();
    // Show which memory choice is in force; until it loads, neither is marked.
    client.matterMemory?.(matterId)
      .then((current) => { if (live.current) setMemory(current); })
      .catch(() => {});
    return () => { live.current = false; };
  }, [matterId]);

  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true); setError("");
    try { await action(); }
    catch (e) { if (live.current) setError(message(e)); }
    finally { if (live.current) setBusy(false); }
  }

  async function createExport() {
    if (busy) return;
    setBusy(true); setError("");
    try {
      const made = await client.exportMatter(matterId);
      notify({ tone: "success", message: "A copy of this chat is ready to download." });
      if (live.current) setExports((list) => [made, ...(list ?? []).filter((x) => x.id !== made.id)]);
    } catch (e) {
      if (!live.current) return;
      setError(statusOf(e) === 409
        ? "This chat changed while the copy was being made. Try again to get an up-to-date copy."
        : message(e));
    } finally { if (live.current) setBusy(false); }
  }

  const download = (item: MatterExport) => run(async () => {
    const full = item.package ? item : await client.matterExport(matterId, item.id);
    if (!full.package) throw new Error("This copy is not available to download. Make a new one.");
    const day = (full.exported_at ?? new Date().toISOString()).slice(0, 10);
    saveFile(`recourse-matter-${matterId}-${day}.json`, JSON.stringify(full.package, null, 2));
  });

  const setLongTerm = (exclude: boolean) => run(async () => {
    const result = await client.setMatterMemory(matterId, exclude);
    if (live.current) setMemory(result);
    notify({ tone: "success", message: exclude
      ? "This chat is kept out of your agent's long-term memory."
      : "Your agent may remember confirmed facts from this chat." });
  });

  const remove = () => run(async () => {
    const status = await client.deleteMatter(matterId);
    if (live.current) { setDeletion(status); setConfirmText(""); }
    notify({ tone: "success", message: status.state === "completed"
      ? "This chat has been deleted."
      : "This chat has been deleted. Some copies are still being removed." });
    onDeleted(status);
  });

  return (
    <div className="matter-manage">
      {error && <p className="error" role="alert">{error}</p>}

      <section className="matter-manage-section" aria-labelledby="manage-export">
        <h3 id="manage-export">Export a copy</h3>
        <p className="muted small">A file with this chat's details, facts and document records, for your own records.</p>
        <button className="secondary" disabled={busy} onClick={() => void createExport()}>Make a copy</button>
        {exports && exports.length > 0 && <ul className="matter-exports">
          {exports.map((item) => (
            <li key={item.id} className="matter-export">
              <span className="matter-export-text">
                <span>{when(item.exported_at)}</span>
                <span className="muted small">{EXPORT_STATES[item.state] ?? item.state}
                  {item.package_hash && <> · <code>{item.package_hash.slice(0, 12)}</code></>}
                  {item.stale_reason === "matter_revision_changed" && " · the chat changed after this copy"}</span>
              </span>
              {item.state === "ready" && <button className="link-btn" disabled={busy} onClick={() => void download(item)}>
                <Download size={14} aria-hidden="true" /> Download</button>}
            </li>
          ))}
        </ul>}
      </section>

      <section className="matter-manage-section" aria-labelledby="manage-memory">
        <h3 id="manage-memory">Long-term memory</h3>
        <p className="muted small">Choose whether your agent may remember confirmed facts from this chat in other chats.</p>
        <div className="builder-actions">
          <button className={memory?.exclude_from_long_term_memory ? "primary" : "secondary"} disabled={busy}
            aria-pressed={memory ? memory.exclude_from_long_term_memory : undefined}
            onClick={() => void setLongTerm(true)}>Keep this chat out</button>
          <button className={memory && !memory.exclude_from_long_term_memory ? "primary" : "secondary"} disabled={busy}
            aria-pressed={memory ? !memory.exclude_from_long_term_memory : undefined}
            onClick={() => void setLongTerm(false)}>Allow remembering</button>
        </div>
        {memory?.exclude_from_long_term_memory && <p className="muted small" role="status">
          Your agent won't use facts from this chat in other chats. The messages stay here in this chat.</p>}
      </section>

      <section className="matter-manage-section matter-manage-danger" aria-labelledby="manage-delete">
        <h3 id="manage-delete">Delete this chat</h3>
        {deletion ? (
          <div role="status">
            <p>{deletion.state === "completed"
              ? "Deleted. Nothing from this chat is kept."
              : "Deleted. Copies held elsewhere are still being removed."}</p>
            {deletion.outstanding_retention_classes.length > 0 && <p className="muted small">
              Still being removed: {deletion.outstanding_retention_classes.map((c) => c.replaceAll("_", " ")).join(", ")}.</p>}
            {deletion.retained_windows.filter((w) => !w.erased).map((w) => (
              <p key={`${w.retention_class}-${w.window_kind}`} className="muted small">{w.disclosure}</p>
            ))}
          </div>
        ) : <>
          <p className="muted small">
            This deletes {matterTitle ? <b>{matterTitle}</b> : "this chat"}, its facts and documents. It withdraws anything
            waiting to be shared, cancels your agent's tasks on it, and invalidates any preview you have not sent.
            It cannot be undone.
          </p>
          <label className="field-label">Type DELETE to confirm
            <input value={confirmText} autoComplete="off" onChange={(e) => setConfirmText(e.target.value)} />
          </label>
          <button className="secondary danger" disabled={busy || confirmText.trim() !== "DELETE"} onClick={() => void remove()}>
            <Trash2 size={14} aria-hidden="true" /> Delete this chat</button>
        </>}
      </section>
    </div>
  );
}
