import { useEffect, useRef, useState } from "react";
import { Check, Download, Trash2 } from "lucide-react";
import { formatDate, useT } from "../i18n/i18n";
import { api, type MatterDeletionStatus, type MatterExport, type MatterMemorySettings } from "../lib/api";
import { friendlyError } from "../lib/errors";
import { exportFileName } from "../lib/chatTitle";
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

function statusOf(e: unknown): number | null {
  return typeof e === "object" && e !== null && "status" in e && typeof (e as { status: unknown }).status === "number"
    ? (e as { status: number }).status : null;
}
const when = (iso: string | null) => iso
  ? formatDate(iso, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })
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
  const t = useT();
  const notify = useToast();
  const [exports, setExports] = useState<MatterExport[] | null>(null);
  const [memory, setMemory] = useState<MatterMemorySettings | null>(null);
  // Deleting asks once more, in place, before anything is deleted.
  const [confirming, setConfirming] = useState(false);
  const [deletion, setDeletion] = useState<MatterDeletionStatus | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const live = useRef(true);

  const exportStates: Record<MatterExport["state"], string> = {
    preparing: t("matters.exportState.preparing"),
    ready: t("matters.exportState.ready"),
    stale: t("matters.exportState.stale"),
    failed: t("matters.exportState.failed"),
  };

  async function loadExports() {
    try {
      const result = await client.matterExports(matterId);
      if (live.current) setExports(result.exports);
    } catch (e) { if (live.current) { setExports([]); setError(friendlyError(e)); } }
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
    catch (e) { if (live.current) setError(friendlyError(e)); }
    finally { if (live.current) setBusy(false); }
  }

  async function createExport() {
    if (busy) return;
    setBusy(true); setError("");
    try {
      const made = await client.exportMatter(matterId);
      notify({ tone: "success", message: t("matters.exportReady") });
      if (live.current) setExports((list) => [made, ...(list ?? []).filter((x) => x.id !== made.id)]);
    } catch (e) {
      if (!live.current) return;
      setError(statusOf(e) === 409
        ? t("matters.exportStaleConflict")
        : friendlyError(e));
    } finally { if (live.current) setBusy(false); }
  }

  const download = (item: MatterExport) => run(async () => {
    const full = item.package ? item : await client.matterExport(matterId, item.id);
    if (!full.package) throw new Error(t("matters.exportUnavailable"));
    // Named by the chat and the day, not by an id (manual test A11).
    saveFile(exportFileName(matterTitle, full.exported_at ?? new Date().toISOString()),
      JSON.stringify(full.package, null, 2));
  });

  const setLongTerm = (exclude: boolean) => run(async () => {
    const result = await client.setMatterMemory(matterId, exclude);
    if (live.current) setMemory(result);
    notify({ tone: "success", message: exclude
      ? t("matters.keptOutToast")
      : t("matters.allowedToast") });
  });

  const remove = () => run(async () => {
    const status = await client.deleteMatter(matterId);
    if (live.current) { setDeletion(status); setConfirming(false); }
    notify({ tone: "success", message: status.state === "completed"
      ? t("matters.deleteCompletedToast")
      : t("matters.deletePendingToast") });
    onDeleted(status);
  });

  return (
    <div className="matter-manage">
      {error && <p className="error" role="alert">{error}</p>}

      <section className="matter-manage-section" aria-labelledby="manage-export">
        <h3 id="manage-export">{t("matters.exportTitle")}</h3>
        <p className="muted small">{t("matters.exportDesc")}</p>
        <button className="secondary" disabled={busy} onClick={() => void createExport()}>{t("matters.makeCopy")}</button>
        {exports && exports.length > 0 && <ul className="matter-exports">
          {exports.map((item) => (
            <li key={item.id} className="matter-export">
              <span className="matter-export-text">
                <span dir="auto">{matterTitle ? `${matterTitle} · ${when(item.exported_at)}` : when(item.exported_at)}</span>
                <span className="muted small">{exportStates[item.state] ?? item.state}
                  {item.stale_reason === "matter_revision_changed" && ` · ${t("matters.exportChanged")}`}</span>
              </span>
              {item.state === "ready" && <button className="link-btn" disabled={busy} onClick={() => void download(item)}>
                <Download size={14} aria-hidden="true" /> {t("matters.download")}</button>}
            </li>
          ))}
        </ul>}
      </section>

      <section className="matter-manage-section" aria-labelledby="manage-memory">
        <h3 id="manage-memory">{t("matters.memoryTitle")}</h3>
        <p className="muted small">{t("matters.memoryDesc")}</p>
        {/* One choice is always in force; it is marked with a tick and said in words. */}
        <div className="memory-choice" role="radiogroup" aria-labelledby="manage-memory">
          {([false, true] as const).map((exclude) => {
            const on = memory ? memory.exclude_from_long_term_memory === exclude : false;
            return (
              <button key={String(exclude)} type="button" role="radio" aria-checked={on}
                className="memory-choice-option" disabled={busy}
                onClick={() => { if (!on) void setLongTerm(exclude); }}>
                <span className="memory-choice-mark" aria-hidden="true">{on && <Check size={14} />}</span>
                {exclude ? t("matters.keepOut") : t("matters.allowRemembering")}
              </button>
            );
          })}
        </div>
        {memory && <p className="muted small" role="status">
          {memory.exclude_from_long_term_memory ? t("matters.keptOutStatus") : t("matters.allowedStatus")}</p>}
      </section>

      <section className="matter-manage-section matter-manage-danger" aria-labelledby="manage-delete">
        <h3 id="manage-delete">{t("matters.deleteTitle")}</h3>
        {deletion ? (
          <div role="status">
            <p>{deletion.state === "completed"
              ? t("matters.deletedCompleted")
              : t("matters.deletedPending")}</p>
            {deletion.outstanding_retention_classes.length > 0 && <p className="muted small">
              {t("matters.stillRemoving", { items: deletion.outstanding_retention_classes.map((c) => c.replaceAll("_", " ")).join(", ") })}</p>}
            {deletion.retained_windows.filter((w) => !w.erased).map((w) => (
              <p key={`${w.retention_class}-${w.window_kind}`} className="muted small">{w.disclosure}</p>
            ))}
          </div>
        ) : <>
          <p className="muted small">
            {matterTitle
              ? t("matters.deleteWarningNamed", { title: matterTitle })
              : t("matters.deleteWarning")}
          </p>
          {confirming ? (
            <div className="matter-delete-confirm" role="group" aria-labelledby="manage-delete-confirm">
              <p id="manage-delete-confirm"><strong>{t("matters.deleteAreYouSure")}</strong></p>
              <div className="builder-actions">
                <button className="secondary danger" disabled={busy} onClick={() => void remove()}>
                  <Trash2 size={14} aria-hidden="true" /> {t("matters.deleteYes")}</button>
                <button className="secondary" disabled={busy} onClick={() => setConfirming(false)}>
                  {t("matters.deleteKeep")}</button>
              </div>
            </div>
          ) : (
            <button className="secondary" disabled={busy} onClick={() => setConfirming(true)}>
              <Trash2 size={14} aria-hidden="true" /> {t("matters.deleteAction")}</button>
          )}
        </>}
      </section>
    </div>
  );
}
