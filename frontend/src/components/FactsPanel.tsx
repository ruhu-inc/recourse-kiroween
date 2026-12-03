// Matter facts: confirmed facts (correctable) and candidate facts the agent
// proposed from the conversation (confirm / reject). A candidate shows the exact
// quote it was drawn from so the user can judge it, and is never shared until
// confirmed. A correction sends the fact version it was based on (If-Match); a
// conflict is reported by the parent, which refetches the latest facts.
//
// On a wide screen the panel is a fixed column. On a narrow one there is no
// room for it beside the conversation, so it is a sheet the user opens from the
// header (`open` / `onClose`): confirming and correcting facts must be possible
// on a phone, since only confirmed facts can ever be shared.
import { titleCase } from "../lib/titleCase";
import React, { useEffect, useRef, useState, type ReactNode } from "react";
import { useT } from "../i18n/i18n";
import type { FactView } from "../lib/api";
import { factLabel, factValue } from "../lib/factLabels";
import { mergeRepeats } from "../lib/factGroups";

export function FactsPanel({
  confirmed,
  candidates,
  notice,
  onConfirm,
  onReject,
  onCorrect,
  open = false,
  onClose,
  error = null,
  children,
}: {
  confirmed: FactView[];
  candidates: FactView[];
  notice: string | null;
  onConfirm: (fact: FactView) => Promise<void>;
  onReject: (fact: FactView) => Promise<void>;
  onCorrect: (fact: FactView, newValue: string) => Promise<void>;
  open?: boolean;
  onClose?: () => void;
  // Shown inside the sheet, which covers the page's own error line.
  error?: string | null;
  // Further sections of the matter panel, such as its documents.
  children?: ReactNode;
}) {
  const t = useT();
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);
  const panel = useRef<HTMLElement | null>(null);

  // As a sheet (phones), the panel is a modal dialog: focus moves in, Tab
  // stays inside, and closing returns focus to whatever opened it.
  useEffect(() => {
    if (!open || typeof document === "undefined") return;
    const opener = document.activeElement as HTMLElement | null;
    panel.current?.querySelector<HTMLElement>(".facts-close")?.focus();
    return () => opener?.focus?.();
  }, [open]);

  function keepFocusInside(e: React.KeyboardEvent) {
    if (!open || e.key !== "Tab" || !panel.current) return;
    const focusable = Array.from(panel.current.querySelectorAll<HTMLElement>(
      "button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex]:not([tabindex='-1'])",
    )).filter((el) => el.offsetParent !== null);
    if (focusable.length === 0) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }

  async function run(id: string, action: () => Promise<void>) {
    setBusyId(id);
    try {
      await action();
    } catch {
      // The parent already surfaced the error or conflict notice.
    } finally {
      setBusyId(null);
    }
  }

  return (
    <aside
      id="matter-facts"
      className={open ? "facts-panel open" : "facts-panel"}
      ref={panel}
      aria-label={t("facts.title")}
      {...(open ? { role: "dialog", "aria-modal": true } : {})}
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose?.();
        else keepFocusInside(e);
      }}
    >
      <div className="panel-title">
        {t("facts.title")}
        {onClose && (
          <button className="link-btn facts-close" onClick={onClose}>
            {t("facts.backToChat")}
          </button>
        )}
      </div>
      {notice && <p className="fact-notice">{notice}</p>}
      {error && <p className="error facts-error" role="alert">{error}</p>}
      {/* Facts that need a decision come first. */}
      {candidates.length > 0 && (
        <>
          <div className="panel-subtitle">{t("facts.awaitingConfirmation")}</div>
          <p className="muted">
            {t("facts.awaitingNote")}
          </p>
          {/* A detail noted more than once is shown once; an answer covers every copy. */}
          {mergeRepeats(candidates).map(({ fact: f, repeats }) => (
            <div key={f.id} className="fact candidate">
              <span className="fact-key">
                {titleCase(factLabel(f.key))}
                {!f.controlled_key && (
                  <span className="badge neutral" title={t("facts.customTitle")}>
                    {t("facts.custom")}
                  </span>
                )}
              </span>
              <span className="fact-value" dir="auto">{factValue(f.value)}</span>
              {f.source_quote && (
                <span className="fact-quote" dir="auto">&ldquo;{f.source_quote}&rdquo;</span>
              )}
              <div className="fact-actions">
                <button
                  className="primary"
                  disabled={busyId === f.id}
                  onClick={() => run(f.id, async () => { for (const x of [f, ...repeats]) await onConfirm(x); })}
                >
                  {t("facts.confirm")}
                </button>
                <button
                  className="secondary"
                  disabled={busyId === f.id}
                  onClick={() => run(f.id, async () => { for (const x of [f, ...repeats]) await onReject(x); })}
                >
                  {t("facts.reject")}
                </button>
              </div>
            </div>
          ))}
        </>
      )}
      <div className="panel-subtitle">{t("facts.confirmed")}</div>
      {confirmed.length === 0 && <p className="muted">{t("facts.noConfirmed")}</p>}
      {mergeRepeats(confirmed).map(({ fact: f }) => (
        <div key={f.id} className="fact">
          <span className="fact-key">{titleCase(factLabel(f.key))}</span>
          {editingId === f.id ? (
            <>
              <input
                className="disclosure-input"
                value={draft}
                dir="auto"
                onChange={(e) => setDraft(e.target.value)}
                aria-label={t("facts.newValueFor", { field: factLabel(f.key) })}
              />
              <div className="fact-actions">
                <button
                  className="primary"
                  disabled={busyId === f.id || !draft.trim() || draft.trim() === f.value}
                  onClick={() =>
                    run(f.id, async () => {
                      await onCorrect(f, draft.trim());
                      setEditingId(null);
                    }).finally(() => setEditingId(null))
                  }
                >
                  {t("facts.saveCorrection")}
                </button>
                <button className="secondary" onClick={() => setEditingId(null)}>
                  {t("facts.cancel")}
                </button>
              </div>
            </>
          ) : (
            <>
              <span className="fact-value" dir="auto">{factValue(f.value)}</span>
              <div className="fact-actions">
                <button
                  className="link-btn"
                  onClick={() => {
                    setEditingId(f.id);
                    setDraft(f.value);
                  }}
                >
                  {t("facts.correct")}
                </button>
              </div>
            </>
          )}
        </div>
      ))}
      {children}
    </aside>
  );
}
