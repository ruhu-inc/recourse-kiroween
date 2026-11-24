import { useEffect, useState } from "react";
import { RefreshCw, ShieldCheck } from "lucide-react";
import {
  api,
  type ScreenerInboxItem,
  type ScreenerScreeningDetail,
  type ScreeningDecisionRequest,
  type ScreeningDecisionResponse,
} from "../lib/api";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";

export interface ScreeningInboxApi {
  listConflictScreeningInbox: (limit?: number) => Promise<{ screenings: ScreenerInboxItem[] }>;
  getScreening: (screeningId: string) => Promise<ScreenerScreeningDetail>;
  recordScreeningDecision: (
    screeningId: string,
    body: ScreeningDecisionRequest,
  ) => Promise<ScreeningDecisionResponse>;
}

export interface ScreeningInboxProps {
  initialItems?: ScreenerInboxItem[];
  version?: number;
  client?: ScreeningInboxApi;
  onDecided?: (response: ScreeningDecisionResponse) => void;
  /** Reports how many screenings wait on your decision, once the list has loaded. */
  onCount?: (count: number) => void;
  /** Shown inside the inbox, which has its own heading, count and refresh. */
  embedded?: boolean;
}

// States that still wait on the screener's decision.
const AWAITING_STATES = new Set(["requested", "in_review"]);

function makeOpId(prefix: string): string {
  const rand = Math.random().toString(36).slice(2, 10);
  return `${prefix}-${Date.now().toString(36)}-${rand}`;
}

const REASON_OPTIONS: Record<ScreeningDecisionRequest["decision"], string[]> = {
  start_review: [],
  clear: ["no_conflict_found"],
  conflict: ["conflict_identified", "cannot_act"],
  needs_information: [
    "need_party_identifiers",
    "need_entity_relationships",
    "need_role_clarification",
  ],
};

const REASON_LABELS: Record<string, string> = {
  no_conflict_found: "No conflict found",
  conflict_identified: "Conflict identified",
  cannot_act: "We cannot act",
  need_party_identifiers: "Need more details to identify the parties",
  need_entity_relationships: "Need to know how the parties are related",
  need_role_clarification: "Need each party's role clarified",
};

type PillTone = "success" | "warning" | "danger" | "info" | "neutral";

// Screening states in plain words, with the pill tone that carries their meaning.
const STATE_VIEW: Record<string, { label: string; tone: PillTone }> = {
  requested: { label: "Awaiting your decision", tone: "warning" },
  in_review: { label: "In review", tone: "info" },
  needs_information: { label: "More information requested", tone: "info" },
  cleared: { label: "Cleared", tone: "success" },
  conflict: { label: "Conflict found", tone: "danger" },
  conflicted: { label: "Conflict found", tone: "danger" },
  unavailable: { label: "Unavailable", tone: "neutral" },
  expired: { label: "Expired", tone: "neutral" },
  withdrawn: { label: "Withdrawn", tone: "neutral" },
};

function humanize(code: string): string {
  const text = code.replaceAll("_", " ").trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : code;
}

// Short codes such as "uk" read as initials; full names are kept as written.
function jurisdictionLabel(value: string): string {
  return value.length <= 3 ? value.toUpperCase() : value;
}

function StatePill({ state }: { state: string }) {
  const view = STATE_VIEW[state] ?? { label: humanize(state), tone: "neutral" as PillTone };
  return (
    <span className={view.tone === "neutral" ? "pill" : `pill pill--${view.tone}`}>{view.label}</span>
  );
}

function formatDay(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return date.toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    ...(sameYear ? {} : { year: "numeric" }),
  });
}

export function ScreeningInbox({
  initialItems,
  version,
  client = api as unknown as ScreeningInboxApi,
  onDecided,
  onCount,
  embedded = false,
}: ScreeningInboxProps) {
  const hasSeedItems = initialItems !== undefined && initialItems.length > 0;
  const [items, setItems] = useState<ScreenerInboxItem[]>(initialItems ?? []);
  const [loaded, setLoaded] = useState<boolean>(hasSeedItems);
  const [selected, setSelected] = useState<ScreenerScreeningDetail | null>(null);
  const [decision, setDecision] = useState<ScreeningDecisionRequest["decision"]>("clear");
  const [reasonCode, setReasonCode] = useState<string>("no_conflict_found");
  const [validDays, setValidDays] = useState<number>(30);
  const [permittedPurpose, setPermittedPurpose] = useState<string>("consultation_request");
  const [filesAllowed, setFilesAllowed] = useState<boolean>(false);
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (hasSeedItems && version === undefined) return;
    let active = true;
    setError(null);
    setBusy(true);
    client
      .listConflictScreeningInbox(50)
      .then((res) => {
        if (active) setItems(res.screenings);
      })
      .catch(() => {
        if (active) setError("Could not load conflict screenings.");
      })
      .finally(() => {
        if (active) {
          setBusy(false);
          setLoaded(true);
        }
      });
    return () => {
      active = false;
    };
  }, [client, version, hasSeedItems]);

  useEffect(() => {
    if (loaded) onCount?.(items.filter((item) => AWAITING_STATES.has(item.state)).length);
  }, [loaded, items, onCount]);

  async function refreshInbox() {
    setError(null);
    setBusy(true);
    try {
      const res = await client.listConflictScreeningInbox(50);
      setItems(res.screenings);
    } catch {
      setError("Could not load conflict screenings.");
    } finally {
      setBusy(false);
      setLoaded(true);
    }
  }

  async function openScreening(screeningId: string) {
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const detail = await client.getScreening(screeningId);
      setSelected(detail);
    } catch {
      setError("Could not open the screening package.");
    } finally {
      setBusy(false);
    }
  }

  function handleDecisionChange(next: ScreeningDecisionRequest["decision"]) {
    setDecision(next);
    const options = REASON_OPTIONS[next];
    setReasonCode(options.length > 0 ? options[0] : "");
  }

  async function submitDecision() {
    if (!selected) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const payload: ScreeningDecisionRequest = {
        operation_id: makeOpId("dec"),
        expected_revision: selected.revision,
        decision,
        reason_code: decision === "start_review" ? null : reasonCode,
        valid_days: decision === "clear" ? validDays : null,
        permitted_purpose:
          decision === "clear" && permittedPurpose.trim() ? permittedPurpose.trim() : null,
        files_allowed: decision === "clear" ? filesAllowed : null,
      };
      const res = await client.recordScreeningDecision(selected.id, payload);
      setSelected({
        ...selected,
        state: res.state,
        effective_state: res.state,
        revision: res.revision,
        expires_at: res.expires_at,
      });
      setItems((prev) =>
        prev.map((item) =>
          item.id === res.id
            ? { ...item, state: res.state, revision: res.revision, expires_at: res.expires_at }
            : item,
        ),
      );
      setNotice("Decision recorded.");
      onDecided?.(res);
    } catch {
      setError("Could not record the decision. Someone may have changed this screening; refresh and try again.");
    } finally {
      setBusy(false);
    }
  }

  const selectedInList = selected !== null && items.some((item) => item.id === selected.id);

  // Opened inside its own row, the row already shows the state and expiry;
  // on its own (the row has gone from the list) the package repeats them.
  const renderPackage = (inline: boolean) => selected && (
    <div className="ux-screening-package" role="region" aria-label="Screening package">
      <div className="ux-row-head">
        <h3 className="ux-subhead">Parties to check</h3>
        {!inline && <StatePill state={selected.effective_state} />}
      </div>
      {(selected.package.topic || selected.package.jurisdiction || (!inline && selected.expires_at)) && (
        <p className="ux-row-meta">
          {[
            selected.package.topic ? humanize(selected.package.topic) : null,
            selected.package.jurisdiction ? jurisdictionLabel(selected.package.jurisdiction) : null,
            !inline && selected.expires_at ? `Expires ${formatDay(selected.expires_at) ?? selected.expires_at}` : null,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}
      <ul className="ux-party-list">
        {selected.package.parties.map((p, idx) => (
          <li key={idx}>
            <span className="ux-party-role">{humanize(p.role)}</span>
            <span className="ux-party-name">{p.name}</span>
          </li>
        ))}
      </ul>

      <div className="ux-decision-form">
        <label className="field-label">
          Decision
          <select
            aria-label="Screening decision"
            value={decision}
            disabled={busy}
            onChange={(e) =>
              handleDecisionChange(e.target.value as ScreeningDecisionRequest["decision"])
            }
          >
            <option value="clear">Clear: no conflict</option>
            <option value="conflict">Conflict</option>
            <option value="needs_information">Needs more information</option>
            <option value="start_review">Start review</option>
          </select>
        </label>

        {REASON_OPTIONS[decision].length > 0 && (
          <label className="field-label">
            Reason
            <select
              aria-label="Reason code"
              value={reasonCode}
              disabled={busy}
              onChange={(e) => setReasonCode(e.target.value)}
            >
              {REASON_OPTIONS[decision].map((rc) => (
                <option key={rc} value={rc}>
                  {REASON_LABELS[rc] ?? humanize(rc)}
                </option>
              ))}
            </select>
          </label>
        )}

        {decision === "clear" && (
          <>
            <label className="field-label">
              Valid days
              <input
                type="number"
                aria-label="Valid days"
                min={1}
                max={180}
                value={validDays}
                disabled={busy}
                onChange={(e) => setValidDays(Number(e.target.value) || 30)}
              />
            </label>
            <label className="field-label">
              Permitted intake purpose
              <input
                type="text"
                aria-label="Permitted intake purpose"
                value={permittedPurpose}
                disabled={busy}
                onChange={(e) => setPermittedPurpose(e.target.value)}
              />
            </label>
            <label className="team-permission ux-decision-wide">
              <input
                type="checkbox"
                checked={filesAllowed}
                disabled={busy}
                onChange={(e) => setFilesAllowed(e.target.checked)}
              />
              Allow files and excerpts to be shared under this clearance
            </label>
          </>
        )}

        <div className="review-actions ux-decision-wide">
          <button type="button" className="primary" disabled={busy} onClick={submitDecision}>
            Record decision
          </button>
          <button type="button" className="secondary" disabled={busy} onClick={() => setSelected(null)}>
            Close package
          </button>
        </div>
      </div>

      <details className="tech-details">
        <summary>Technical details</summary>
        <dl>
          <dt>Screening ID</dt>
          <dd>{selected.id}</dd>
          <dt>Revision</dt>
          <dd>{selected.revision}</dd>
          <dt>State</dt>
          <dd>{selected.effective_state}</dd>
          {selected.expires_at && (
            <>
              <dt>Expires</dt>
              <dd>{selected.expires_at}</dd>
            </>
          )}
          <dt>Package hash</dt>
          <dd>{selected.package_hash}</dd>
        </dl>
      </details>
    </div>
  );

  return (
    <section className="console-step ux-inbox-section" aria-label="Conflict screening inbox">
      <div className="console-step-head">
        <h2>
          {embedded ? "Conflict Checks" : "Conflict Screenings"}
          {!embedded && loaded && items.length > 0 && <span className="num"> ({items.length})</span>}
        </h2>
        {!embedded && (
          <button
            type="button"
            className="link-btn ux-refresh"
            aria-label="Refresh conflict screenings"
            disabled={busy}
            onClick={refreshInbox}
          >
            <RefreshCw size={14} aria-hidden="true" /> Refresh
          </button>
        )}
      </div>
      <p className="muted ux-section-lede">
        Each request shows only how many parties are involved. Open the package to see their
        names. Every time a package is opened, it is recorded in the audit log.
      </p>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="ux-notice" role="status">
          {notice}
        </p>
      )}

      {!loaded ? (
        <Skeleton label="Loading conflict screenings" variant="cards" count={1} />
      ) : items.length === 0 ? (
        <EmptyState icon={<ShieldCheck size={22} />} title="No conflict screenings to decide">
          When someone asks you to check for conflicts before sharing their matter, the request
          appears here.
        </EmptyState>
      ) : (
        <ul className="ux-row-list">
          {items.map((item) => {
            const expires = formatDay(item.expires_at);
            const requested = formatDay(item.requested_at);
            const isOpen = selected?.id === item.id;
            return (
              <li key={item.id} className="ux-row" data-open={isOpen || undefined}>
                <div className="ux-row-head">
                  <span className="ux-row-title">
                    Conflict check · <span className="num">{item.party_count}</span>{" "}
                    {item.party_count === 1 ? "party" : "parties"}
                  </span>
                  <StatePill state={item.state} />
                </div>
                <div className="ux-row-body">
                  <p className="ux-row-meta">
                    {expires && <strong className="ux-row-due">Expires {expires}</strong>}
                    {expires && requested && " · "}
                    {requested && `Requested ${requested}`}
                  </p>
                  {!isOpen && (
                    <button
                      type="button"
                      className="secondary"
                      disabled={busy}
                      onClick={() => openScreening(item.id)}
                    >
                      Open package
                    </button>
                  )}
                </div>
                {isOpen ? (
                  renderPackage(true)
                ) : (
                  <details className="tech-details">
                    <summary>Technical details</summary>
                    <dl>
                      <dt>Screening ID</dt>
                      <dd>{item.id}</dd>
                      <dt>Revision</dt>
                      <dd>{item.revision}</dd>
                      {item.expires_at && (
                        <>
                          <dt>Expires</dt>
                          <dd>{item.expires_at}</dd>
                        </>
                      )}
                    </dl>
                  </details>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {selected && !selectedInList && renderPackage(false)}
    </section>
  );
}
