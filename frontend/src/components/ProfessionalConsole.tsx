import { friendlyError } from "../lib/errors";
import { ScreeningInbox } from "./Disclosures";
import { PageHeader } from "./PageHeader";
import { ConsultationInbox } from "./ConsultationInbox";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { titleCase } from "../lib/titleCase";
import { ProfessionalBuilder } from "./ProfessionalBuilder";
import { HumanConversation } from "./HumanConversation";
import { ConnectionsPanel } from "./ConnectionsPanel";
import { LegalAgentsPanel } from "./LegalAgentsPanel";
import { BillingConsolePanel } from "./BillingConsolePanel";
import { ProfessionalReferralsPanel } from "./ReferralsPanel";
import { UsageBudgetsPanel } from "./UsageBudgetsPanel";
import { Avatar } from "./Avatar";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";
import { MessageContent } from "./MessageContent";
import { Tabs } from "./Tabs";
import { useToast } from "./Toast";
import {
  Bot,
  CalendarCheck,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  FileCheck2,
  Handshake,
  Inbox,
  Lock,
  MessageSquareText,
  MessagesSquare,
  Receipt,
  RefreshCw,
  Scale,
  Send,
  ShieldCheck,
  Users,
} from "lucide-react";
import {
  api,
  req,
  REPLY_SCOPES,
  SUBSTANTIVE_UNAVAILABLE,
  type ConversationListItem,
  type Firm,
  type PrivateDraftItem,
  type Profile,
  type ReviewItem,
} from "../lib/api";

if (typeof window !== "undefined") {
  void import("../styles/ux-console.css");
}

type InboxSelection =
  | { kind: "review"; id: string }
  | { kind: "private"; id: string }
  | { kind: "conversation"; threadId: string };

interface HeldAssessmentCitation {
  finding_id: string;
  provider?: string | null;
  anchor_id?: string | null;
  source_id?: string | null;
  version_id?: string | null;
  quote?: string | null;
  currentness?: string | null;
  snapshot_state?: string | null;
}

interface HeldAssessmentReviewSummary {
  review_id: string;
  state: string;
  matter_id: string;
  assessment_revision_id: string;
  assessment_revision: number;
  assessment_hash: string;
  exact_reply_hash: string;
  required_reviewer_scope?: Record<string, unknown>;
  recipient_agent_id?: string | null;
  deadline_at?: string | null;
  invalidation_reason?: string | null;
  created_at?: string | null;
  /** Opening words of the exact reply, so the row says what it is about. */
  reply_preview?: string | null;
}

interface HeldAssessmentReviewDetail extends HeldAssessmentReviewSummary {
  exact_reply_text: string;
  citations?: HeldAssessmentCitation[];
  /** Reviewer-only signals stored with the assessment. `unverified_specifics` maps a
   *  finding id (or "summary") to dates, amounts or periods found in no cited
   *  passage, confirmed fact or selected document (research-quality R7). */
  validation?: { unverified_specifics?: Record<string, string[]> } | null;
  live_recheck?: {
    valid: boolean;
    reasons: string[];
    evidence_hash?: string;
    reading_hash?: string;
    assessment_hash?: string;
  };
}

interface HeldAssessmentRecheckResponse {
  review_id: string;
  state: string;
  valid: boolean;
  reasons: string[];
  invalidation_reason?: string | null;
}

// Held assessment states in plain words, with the pill tone for their meaning.
function heldStateView(state: string): { label: string; tone: "success" | "warning" | "danger" | "info" | "neutral" } {
  switch (state) {
    case "pending":
      return { label: "Awaiting your review", tone: "warning" };
    case "approved":
      return { label: "Approved", tone: "success" };
    case "rejected":
      return { label: "Rejected", tone: "danger" };
    case "invalidated":
      return { label: "No longer valid", tone: "danger" };
    case "expired":
      return { label: "Expired", tone: "neutral" };
    default: {
      const text = state.replaceAll("_", " ");
      return { label: text.charAt(0).toUpperCase() + text.slice(1), tone: "neutral" };
    }
  }
}

function HeldAssessmentsSection({
  version,
  onChanged,
  onCount,
}: {
  version: number;
  onChanged?: () => void;
  /** Reports how many assessments wait on your decision, once the list has loaded. */
  onCount?: (count: number) => void;
}) {
  const [items, setItems] = useState<HeldAssessmentReviewSummary[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [details, setDetails] = useState<Record<string, HeldAssessmentReviewDetail>>({});
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [rejectingId, setRejectingId] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const notify = useToast();

  const loadList = useCallback(async () => {
    if (typeof req !== "function") return;
    try {
      const res = await req<{ items?: HeldAssessmentReviewSummary[] }>(
        "GET",
        "/v1/reviews/held-assessments",
      );
      setItems(Array.isArray(res?.items) ? res.items : []);
    } catch {
      // Quietly hide when endpoint returns 404 or is unavailable for this account.
      setItems([]);
    } finally {
      setLoaded(true);
    }
  }, []);

  useEffect(() => {
    void loadList();
  }, [loadList, version]);

  useEffect(() => {
    if (loaded) onCount?.(items.filter((item) => item.state === "pending").length);
  }, [loaded, items, onCount]);

  async function ensureDetail(reviewId: string): Promise<HeldAssessmentReviewDetail | null> {
    if (details[reviewId]) return details[reviewId];
    if (typeof req !== "function") return null;
    const detail = await req<HeldAssessmentReviewDetail>(
      "GET",
      `/v1/reviews/held-assessments/${encodeURIComponent(reviewId)}`,
    );
    setDetails((prev) => ({ ...prev, [reviewId]: detail }));
    return detail;
  }

  async function handleInspect(reviewId: string) {
    if (expandedId === reviewId) {
      setExpandedId(null);
      return;
    }
    setActionError(null);
    setNotice(null);
    setBusyId(reviewId);
    try {
      await ensureDetail(reviewId);
      setExpandedId(reviewId);
    } catch (err) {
      setActionError(err instanceof Error ? friendlyError(err) : "Could not load this assessment.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleRecheck(reviewId: string) {
    if (typeof req !== "function") return;
    setActionError(null);
    setNotice(null);
    setBusyId(reviewId);
    try {
      const res = await req<HeldAssessmentRecheckResponse>(
        "POST",
        `/v1/reviews/held-assessments/${encodeURIComponent(reviewId)}/recheck`,
      );
      setNotice(
        res.valid
          ? "Recheck passed: the cited sources and the deadline are still current."
          : `Recheck failed: this assessment is no longer valid (${(res.reasons.join(", ") || res.state).replaceAll("_", " ")}).`,
      );
      const refreshed = await req<HeldAssessmentReviewDetail>(
        "GET",
        `/v1/reviews/held-assessments/${encodeURIComponent(reviewId)}`,
      ).catch(() => null);
      if (refreshed) {
        setDetails((prev) => ({ ...prev, [reviewId]: refreshed }));
      }
      await loadList();
      onChanged?.();
    } catch (err) {
      setActionError(err instanceof Error ? friendlyError(err) : "Could not recheck held assessment.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleApprove(item: HeldAssessmentReviewSummary) {
    if (typeof req !== "function") return;
    setActionError(null);
    setNotice(null);
    setBusyId(item.review_id);
    try {
      const detail = await ensureDetail(item.review_id);
      if (!detail || !detail.exact_reply_text) {
        setActionError("The exact reply is not available yet, so it cannot be approved.");
        return;
      }
      if (detail.live_recheck && !detail.live_recheck.valid) {
        setActionError(
          `You can't approve this: the recheck failed (${(detail.live_recheck.reasons.join(", ") || "no longer valid").replaceAll("_", " ")}).`,
        );
        return;
      }
      await req("POST", `/v1/reviews/held-assessments/${encodeURIComponent(item.review_id)}/approve`, {
        expected_revision: detail.assessment_revision,
        expected_assessment_hash: detail.assessment_hash,
        expected_reply_text: detail.exact_reply_text,
      });
      notify({ tone: "success", message: "Assessment approved." });
      setNotice("Assessment approved.");
      await loadList();
      onChanged?.();
    } catch (err) {
      setActionError(err instanceof Error ? friendlyError(err) : "Could not approve held assessment.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleReject(reviewId: string) {
    if (typeof req !== "function") return;
    const reason = rejectReason.trim();
    if (!reason) {
      setActionError("Give a short reason for rejecting it (up to 128 characters).");
      return;
    }
    setActionError(null);
    setNotice(null);
    setBusyId(reviewId);
    try {
      await req("POST", `/v1/reviews/held-assessments/${encodeURIComponent(reviewId)}/reject`, {
        reason: reason.slice(0, 128),
      });
      notify({ tone: "info", message: "Assessment rejected. Nothing was sent." });
      setRejectingId(null);
      setRejectReason("");
      setNotice("Assessment rejected. Nothing was sent.");
      await loadList();
      onChanged?.();
    } catch (err) {
      setActionError(err instanceof Error ? friendlyError(err) : "Could not reject held assessment.");
    } finally {
      setBusyId(null);
    }
  }

  // Shown inside the inbox, which carries the count and the refresh.
  if (!loaded) return null;
  if (items.length === 0) {
    return (
      <section className="console-step ux-inbox-section" aria-label="Held assessments">
        <div className="console-step-head">
          <h2>Held Assessments</h2>
        </div>
        <EmptyState icon={<Scale size={22} />} title="No held assessments">
          Legal assessments that need a qualified lawyer&apos;s approval wait here.
        </EmptyState>
      </section>
    );
  }

  return (
    <section
      className="console-step ux-inbox-section"
      aria-label="Held assessments"
      data-testid="held-assessments-section"
    >
      <div className="console-step-head">
        <h2>Held Assessments</h2>
      </div>
      <p className="muted ux-section-lede">
        Legal assessments drawn from official sources wait here until a qualified lawyer approves
        them. Read the exact reply and its sources, recheck them, then approve or reject it.
      </p>

      {notice && (
        <p className="ux-notice" role="status">
          {notice}
        </p>
      )}
      {actionError && (
        <p className="error" role="alert">
          {actionError}
        </p>
      )}

      <ul className="ux-row-list">
        {items.map((item) => {
          const detail = details[item.review_id];
          const expanded = expandedId === item.review_id;
          const busy = busyId === item.review_id;
          const isPending = item.state === "pending";
          const liveInvalid = detail?.live_recheck?.valid === false;
          const state = heldStateView(item.state);
          const deadline = formatActivityTime(item.deadline_at ?? undefined);
          const created = formatActivityTime(item.created_at ?? undefined);

          return (
            <li
              key={item.review_id}
              className="ux-row"
              data-open={expanded || undefined}
              data-testid={`held-assessment-${item.review_id}`}
            >
              <div className="ux-row-head">
                <span className="ux-row-title">Legal assessment, version {item.assessment_revision}</span>
                <span className={state.tone === "neutral" ? "pill" : `pill pill--${state.tone}`}>
                  {state.label}
                </span>
              </div>
              {item.reply_preview && !expanded && (
                <p className="ux-row-preview">“{item.reply_preview}”</p>
              )}
              <p className="ux-row-meta">
                {deadline ? (
                  <strong className="ux-row-due">
                    <Clock size={14} aria-hidden="true" /> Decide by {deadline}
                  </strong>
                ) : (
                  "No deadline set"
                )}
                {created && ` · Held ${created}`}
              </p>
              {item.invalidation_reason && (
                <p className="ux-row-warning" role="status">
                  No longer valid: {item.invalidation_reason.replaceAll("_", " ")}
                </p>
              )}

              {expanded && detail && (
                <div className="ux-draft-frame">
                  <div className="ux-draft-frame-label">
                    <span>Exact reply</span>
                    <span className="ux-draft-lock-note">Sent exactly as shown unless you edit it</span>
                  </div>
                  <div className="review-draft">
                    <MessageContent text={detail.exact_reply_text} />
                  </div>
                  {detail.live_recheck && (
                    <p className="ux-recheck" role="status">
                      <span className={detail.live_recheck.valid ? "pill pill--success" : "pill pill--danger"}>
                        {detail.live_recheck.valid ? "Recheck passed" : "Recheck failed"}
                      </span>{" "}
                      {detail.live_recheck.valid
                        ? "The cited sources and the deadline are still current."
                        : `Do not approve: ${detail.live_recheck.reasons.join(", ").replaceAll("_", " ") || "it is no longer valid"}.`}
                    </p>
                  )}
                  {(() => {
                    // Never a gate: shown so the lawyer checks these before approving.
                    const specifics = Object.values(detail.validation?.unverified_specifics ?? {}).flat();
                    const unique = [...new Set(specifics)];
                    return unique.length > 0 ? (
                      <>
                        <h3 className="ux-subhead">{titleCase("Details to check")}</h3>
                        <p className="muted">
                          These dates, amounts or periods don't appear in any cited source, confirmed
                          fact or selected document. Check them before you approve.
                        </p>
                        <ul aria-label="Details to check">
                          {unique.map((item) => <li key={item}>{item}</li>)}
                        </ul>
                      </>
                    ) : null;
                  })()}
                  {detail.citations && detail.citations.length > 0 && (
                    <>
                      <h3 className="ux-subhead">Sources cited</h3>
                      <ul className="ux-citation-list" aria-label="Cited official-corpus snapshots">
                        {detail.citations.map((cit, idx) => (
                          <li key={`${cit.finding_id}-${cit.anchor_id ?? idx}`}>
                            <span className="ux-citation-ref">
                              {cit.source_id ?? "Source"}
                              {cit.anchor_id && <span className="muted"> · {cit.anchor_id}</span>}
                            </span>
                            <span className={cit.snapshot_state === "active" ? "pill pill--success" : "pill pill--warning"}>
                              {cit.snapshot_state === "active"
                                ? "Current"
                                : cit.snapshot_state
                                  ? cit.snapshot_state.replaceAll("_", " ")
                                  : "Not checked"}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                </div>
              )}

              <div className="review-actions ux-held-actions">
                {isPending && (
                  <>
                    {/* A lawyer approves only what they have read: the approve
                        action appears once the exact reply and sources are open. */}
                    {expanded && detail ? (
                      <button
                        type="button"
                        className="primary"
                        disabled={busy || liveInvalid}
                        onClick={() => void handleApprove(item)}
                      >
                        Approve assessment
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="primary"
                        disabled={busy}
                        aria-expanded={false}
                        onClick={() => void handleInspect(item.review_id)}
                      >
                        Read the assessment
                      </button>
                    )}
                    <button
                      type="button"
                      className="secondary danger"
                      disabled={busy}
                      aria-expanded={rejectingId === item.review_id}
                      onClick={() => {
                        setRejectingId(rejectingId === item.review_id ? null : item.review_id);
                        setRejectReason("");
                        setActionError(null);
                      }}
                    >
                      Reject assessment
                    </button>
                  </>
                )}
                <span className="ux-quiet-actions">
                  {(expanded || !isPending) && (
                    <button
                      type="button"
                      className="link-btn"
                      disabled={busy}
                      aria-expanded={expanded}
                      onClick={() => void handleInspect(item.review_id)}
                    >
                      {expanded ? "Hide details" : "Inspect"}
                    </button>
                  )}
                  <button
                    type="button"
                    className="link-btn"
                    disabled={busy}
                    onClick={() => void handleRecheck(item.review_id)}
                  >
                    Recheck
                  </button>
                </span>
              </div>

              {rejectingId === item.review_id && (
                <div className="ux-approval-panel">
                  <label className="field-label" htmlFor={`reject-reason-${item.review_id}`}>
                    Why are you rejecting it?
                  </label>
                  <input
                    id={`reject-reason-${item.review_id}`}
                    type="text"
                    maxLength={128}
                    placeholder="A short reason, up to 128 characters"
                    value={rejectReason}
                    onChange={(e) => setRejectReason(e.target.value)}
                    disabled={busy}
                  />
                  <div className="review-actions">
                    <button
                      type="button"
                      className="secondary danger"
                      disabled={busy || !rejectReason.trim()}
                      onClick={() => void handleReject(item.review_id)}
                    >
                      Confirm rejection
                    </button>
                    <button
                      type="button"
                      className="secondary"
                      disabled={busy}
                      onClick={() => {
                        setRejectingId(null);
                        setRejectReason("");
                      }}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              )}

              <details className="tech-details">
                <summary>Technical details</summary>
                <dl>
                  <dt>Review ID</dt>
                  <dd>{item.review_id}</dd>
                  <dt>Matter</dt>
                  <dd>{item.matter_id}</dd>
                  <dt>Assessment revision</dt>
                  <dd>
                    {item.assessment_revision} ({item.assessment_revision_id})
                  </dd>
                  <dt>Assessment hash</dt>
                  <dd>{item.assessment_hash}</dd>
                  <dt>Reply hash</dt>
                  <dd>{item.exact_reply_hash}</dd>
                  <dt>State</dt>
                  <dd>{item.state}</dd>
                  {item.deadline_at && (
                    <>
                      <dt>Deadline</dt>
                      <dd>{item.deadline_at}</dd>
                    </>
                  )}
                  {item.recipient_agent_id && (
                    <>
                      <dt>Recipient agent</dt>
                      <dd>{item.recipient_agent_id}</dd>
                    </>
                  )}
                </dl>
              </details>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function formatActivityTime(iso?: string): string | null {
  if (!iso) return null;
  return new Date(iso).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function summarizePreview(text: string): string {
  const compact = text.replace(/\s+/g, " ").trim();
  return compact.length > 140 ? `${compact.slice(0, 137)}…` : compact;
}

// The opening sentence of a draft, as plain text, for the inbox list.
function firstSentence(text: string): string {
  const line =
    text
      .split(/\r?\n/)
      .map((l) => l.replace(/^\s*(?:#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)]\s+)/, "").trim())
      .find(Boolean) ?? "";
  const plain = line
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/\*\*|__|`/g, "");
  const sentence = plain.match(/^.+?[.!?](?=\s|$)/);
  return summarizePreview(sentence ? sentence[0] : plain);
}

// One inbox, several queues. Each view shows one queue; the count is what
// waits on you there.
type InboxView = "review" | "held" | "screening" | "consultation" | "private" | "conversations";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

const INBOX_VIEWS: Array<{ id: InboxView; label: string; icon: ReactNode; countLabel: (n: number) => string }> = [
  { id: "review", label: "Needs review", icon: <FileCheck2 size={16} aria-hidden="true" />, countLabel: (n) => `${n} awaiting your review` },
  { id: "held", label: "Held assessments", icon: <Scale size={16} aria-hidden="true" />, countLabel: (n) => `${n} awaiting your review` },
  { id: "screening", label: "Conflict checks", icon: <ShieldCheck size={16} aria-hidden="true" />, countLabel: (n) => `${n} awaiting your decision` },
  { id: "consultation", label: "Consultations", icon: <CalendarCheck size={16} aria-hidden="true" />, countLabel: (n) => `${n} awaiting your decision` },
  { id: "private", label: "Private drafts", icon: <Lock size={16} aria-hidden="true" />, countLabel: (n) => plural(n, "draft", "drafts") },
  { id: "conversations", label: "Conversations", icon: <MessagesSquare size={16} aria-hidden="true" />, countLabel: (n) => plural(n, "conversation", "conversations") },
];

// Views that list items beside the open one; the others bring their own list.
const SPLIT_VIEWS: ReadonlySet<InboxView> = new Set(["review", "private", "conversations"]);

const SPLIT_VIEW_LEDE: Partial<Record<InboxView, string>> = {
  review: "Replies your agents prepared, waiting for your approval.",
  private:
    "Drafts kept privately before prepared replies went to review. They were never sent and can't be approved.",
  conversations: "Conversations with your agents. Open one to read it, take over, or hand it back.",
};

const SPLIT_VIEW_EMPTY: Partial<Record<InboxView, string>> = {
  review: "No drafts awaiting approval.",
  private: "No prepare-only drafts.",
  conversations: "No active conversations.",
};

function sameSelection(a: InboxSelection, b: InboxSelection): boolean {
  if (a.kind === "conversation") return b.kind === "conversation" && a.threadId === b.threadId;
  if (b.kind === "conversation") return false;
  return a.kind === b.kind && a.id === b.id;
}

// J and K move between items, but never while someone is typing.
function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  return ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

// What the enquirer asked (their own words, while you may still read them),
// which of your agents received it, and when it last changed.
function conversationTitle(item: ConversationListItem): string {
  return item.subject?.trim() || "Enquiry";
}

function ConversationButton({ item, onOpen, selected = false, humanControlled = false }: {
  item: ConversationListItem;
  onOpen: () => void;
  selected?: boolean;
  humanControlled?: boolean;
}) {
  const when = formatActivityTime(item.updated_at);
  const name = conversationTitle(item);
  return (
    <button type="button" className="secondary conversation-row" aria-current={selected || undefined} onClick={onOpen}>
      <Avatar kind="person" name="Enquirer" seed={`client:${item.thread_id}`} size="md" />
      <span className="conversation-text">
        <span className="ux-conversation-row-meta">
          <span className="conversation-name">{name}</span>
          {humanControlled && (
            <span className="ux-status-badge ux-status-badge--human">Human control</span>
          )}
        </span>
        <span className="conversation-time">
          {item.agent_display_name && <>To {item.agent_display_name}</>}
          {item.agent_display_name && when && " · "}
          {when && <>Last activity {when}</>}
        </span>
      </span>
    </button>
  );
}

// The professional side: create a profile, verify, configure and publish an
// agent, and work a review inbox. Everything drives the real endpoints — a
// published config is what the firm agent reasons over (no canned behaviour).
// The page title for each practice section: the same words as its sidebar item.
const PRACTICE_TITLES: Record<string, string> = {
  inbox: "Inbox", agent: "Client Agents", legal_agents: "Legal Work", conversations: "Conversations",
  connections: "Connections", referrals: "Referrals", billing: "Billing", team: "Team",
};

export function ProfessionalConsole({ startTab = "inbox", tab: shownTab, onTabChange, onChanged, sectionsInSidebar = false }: {
  startTab?: string;
  // When the app's navigation picks the tab, it passes it here.
  tab?: string;
  onTabChange?: (tab: string) => void;
  // Lets the navigation update its "awaiting review" count.
  onChanged?: () => void;
  // The sidebar lists the practice's sections, so the tab row shows only on phones.
  sectionsInSidebar?: boolean;
} = {}) {
  const [inboxVersion, setInboxVersion] = useState(0);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [firms, setFirms] = useState<Firm[]>([]);
  const [selectedFirmId, setSelectedFirmId] = useState<string>("");
  const [activeProfileId, setActiveProfileId] = useState<string>("");
  const [reviews, setReviews] = useState<ReviewItem[]>([]);
  const [privateDrafts, setPrivateDrafts] = useState<PrivateDraftItem[]>([]);
  const [humanConversations, setHumanConversations] = useState<Array<ConversationListItem & { review_id: string | null }>>([]);
  const [selectedConversation, setSelectedConversation] = useState<string | null>(null);
  // Opened from a draft's Edit: taking over starts the reply from that draft.
  const [editingDraft, setEditingDraft] = useState(false);
  const [conversations, setConversations] = useState<ConversationListItem[]>([]);
  const [selectedThread, setSelectedThread] = useState<string | null>(null);
  const [selection, setSelection] = useState<InboxSelection | null>(null);
  const [mobileView, setMobileView] = useState<"list" | "detail">("list");
  const [error, setError] = useState<string | null>(null);
  const [scopes, setScopes] = useState<Record<string, string>>({});
  // The view someone chose, or settled once every count is known. Until then
  // the inbox opens on the first view with something waiting.
  const [pickedView, setPickedView] = useState<InboxView | null>(null);
  const [inboxLoaded, setInboxLoaded] = useState(false);
  const [queueCounts, setQueueCounts] = useState<Partial<Record<"held" | "screening" | "consultation", number>>>({});
  const notify = useToast();
  const reportHeld = useCallback((n: number) => setQueueCounts((c) => (c.held === n ? c : { ...c, held: n })), []);
  const reportScreening = useCallback(
    (n: number) => setQueueCounts((c) => (c.screening === n ? c : { ...c, screening: n })),
    [],
  );
  const reportConsultation = useCallback(
    (n: number) => setQueueCounts((c) => (c.consultation === n ? c : { ...c, consultation: n })),
    [],
  );

  useEffect(() => {
    if (error) notify({ tone: "error", message: error });
  }, [error, notify]);

  async function refreshInbox() {
    try {
      const [r, held, threads, loadedProfiles, loadedFirms] = await Promise.all([
        api.reviewInbox(),
        api.humanConversations(),
        api.professionalConversations(),
        typeof api.myProfiles === "function"
          ? api.myProfiles().catch(() => [] as Profile[])
          : Promise.resolve([] as Profile[]),
        typeof api.firms === "function"
          ? api.firms().then((res) => res?.firms ?? []).catch(() => [] as Firm[])
          : Promise.resolve([] as Firm[]),
      ]);
      const nextPrivateDrafts = r.private_drafts ?? [];
      setInboxVersion((value) => value + 1);
      setProfiles(loadedProfiles);
      setFirms(loadedFirms);
      setActiveProfileId((prev) =>
        loadedProfiles.some((p) => p.id === prev) ? prev : (loadedProfiles[0]?.id ?? ""),
      );
      setSelectedFirmId((prev) =>
        loadedFirms.some((f) => f.id === prev) ? prev : (loadedFirms[0]?.id ?? ""),
      );
      setReviews(r.reviews);
      setPrivateDrafts(nextPrivateDrafts);
      setHumanConversations(held.conversations);
      setConversations(threads.conversations);
      setInboxLoaded(true);
      onChanged?.();
    } catch (e) {
      setError(friendlyError(e));
    }
  }

  useEffect(() => {
    refreshInbox();
  }, []);

  async function decide(review: ReviewItem, approve: boolean) {
    setError(null);
    setPickedView((picked) => picked ?? "review");
    // Once this one is decided, open the one after it (or before it, at the end).
    const index = reviews.findIndex((r) => r.review_id === review.review_id);
    const next = reviews[index + 1] ?? (index > 0 ? reviews[index - 1] : undefined);
    try {
      if (approve) {
        if (!review.content_available || review.draft_content === null || review.hold_reason) {
          setError(review.hold_reason ?? "This response is not available for approval.");
          return;
        }
        const scope = scopes[review.review_id];
        if (!scope) {
          setError("Choose what this reply is for before sending.");
          return;
        }
        await api.approveReview(review.review_id, review.draft_content, scope);
        notify({ tone: "success", message: "Reply approved for delivery." });
      } else {
        await api.rejectReview(review.review_id);
        notify({ tone: "info", message: "Draft rejected. Nothing was sent." });
      }
      await refreshInbox();
      setSelection(next ? { kind: "review", id: next.review_id } : null);
    } catch (e) {
      setError(friendlyError(e));
    }
  }

  const [ownTab, setOwnTab] = useState(startTab);
  const tab = shownTab ?? ownTab;
  // A section opened for the first time paints a loading state at once and is
  // mounted a frame later, so the old page never sits there while it builds.
  const [readyTabs, setReadyTabs] = useState<ReadonlySet<string>>(() => new Set([tab]));
  const tabReady = readyTabs.has(tab);
  useEffect(() => {
    if (tabReady) return;
    const ready = () => setReadyTabs((shown) => (shown.has(tab) ? shown : new Set(shown).add(tab)));
    if (typeof window === "undefined" || typeof window.requestAnimationFrame !== "function") {
      ready();
      return;
    }
    let timer: number | undefined;
    const frame = window.requestAnimationFrame(() => { timer = window.setTimeout(ready, 0); });
    return () => {
      window.cancelAnimationFrame(frame);
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [tab, tabReady]);
  const section = (id: string, panel: ReactNode): ReactNode =>
    readyTabs.has(id) ? panel : <Skeleton label="Loading" variant="page" />;
  const setTab = (next: string) => {
    setOwnTab(next);
    onTabChange?.(next);
  };
  const openConversation = (open: () => void) => {
    open();
    setTab("conversations");
  };
  const selectItem = (next: InboxSelection) => {
    setSelection(next);
    setMobileView("detail");
  };

  const heldThreads = new Set(humanConversations.map((c) => c.thread_id));
  const otherConversations = conversations.filter((c) => !heldThreads.has(c.thread_id));
  const selectedDetail = selectedThread ? (
    <HumanConversation key={selectedThread} threadId={selectedThread} onChanged={refreshInbox} />
  ) : selectedConversation ? (
    <HumanConversation key={selectedConversation} reviewId={selectedConversation} onChanged={refreshInbox}
      editDraft={editingDraft} />
  ) : null;

  // The agent that answered, by its own name. Client and matter details stay
  // inside the conversation, so the list never shows them.
  const agentName = (agentId?: string | null) =>
    (agentId ? profiles.find((p) => p.agent_id === agentId)?.display_name : undefined) ?? "Your agent";

  // A conversation under your control is listed once, ahead of the rest.
  const inboxConversations: Array<{ item: ConversationListItem; human: boolean }> = [];
  {
    const seen = new Set<string>();
    for (const item of humanConversations) {
      if (seen.has(item.thread_id)) continue;
      seen.add(item.thread_id);
      inboxConversations.push({ item, human: true });
    }
    for (const item of conversations) {
      if (seen.has(item.thread_id)) continue;
      seen.add(item.thread_id);
      inboxConversations.push({ item, human: false });
    }
  }

  const conversationCount = inboxConversations.length;

  const viewCounts: Record<InboxView, number | undefined> = {
    review: inboxLoaded ? reviews.length : undefined,
    held: queueCounts.held,
    screening: queueCounts.screening,
    consultation: queueCounts.consultation,
    private: inboxLoaded ? privateDrafts.length : undefined,
    conversations: inboxLoaded ? inboxConversations.length : undefined,
  };
  const firstWaiting = INBOX_VIEWS.find((v) => (viewCounts[v.id] ?? 0) > 0)?.id ?? "review";
  const view: InboxView = pickedView ?? firstWaiting;
  const allCounted = INBOX_VIEWS.every((v) => viewCounts[v.id] !== undefined);
  useEffect(() => {
    if (pickedView === null && allCounted) setPickedView(firstWaiting);
  }, [pickedView, allCounted, firstWaiting]);
  // Anything someone does in the inbox keeps it on the view they are working in.
  const holdView = () => setPickedView((picked) => picked ?? view);
  const chooseView = (next: InboxView) => {
    setPickedView(next);
    setMobileView("list");
  };

  const isSplitView = SPLIT_VIEWS.has(view);
  const viewEntries: InboxSelection[] =
    view === "review"
      ? reviews.map((r) => ({ kind: "review", id: r.review_id }))
      : view === "private"
        ? privateDrafts.map((d) => ({ kind: "private", id: d.review_id }))
        : view === "conversations"
          ? inboxConversations.map(({ item }) => ({ kind: "conversation", threadId: item.thread_id }))
          : [];
  const chosenIndex = selection ? viewEntries.findIndex((e) => sameSelection(e, selection)) : -1;
  // Nothing chosen in this view yet: the first item opens.
  const position = chosenIndex >= 0 ? chosenIndex : viewEntries.length > 0 ? 0 : -1;
  const current = position >= 0 ? viewEntries[position] : null;
  const isCurrent = (candidate: InboxSelection) => current !== null && sameSelection(current, candidate);

  // Moves to the next (1) or previous (-1) item in this view; false at either end.
  function step(delta: 1 | -1): boolean {
    if (!isSplitView || position < 0) return false;
    const target = viewEntries[position + delta];
    if (!target) return false;
    setPickedView((picked) => picked ?? view);
    setSelection(target);
    if (typeof window !== "undefined") {
      window.requestAnimationFrame(() => {
        document
          .querySelector(".ux-inbox-layout .ux-inbox-item[aria-current='true']")
          ?.scrollIntoView({ block: "nearest" });
      });
    }
    return true;
  }
  const stepRef = useRef(step);
  stepRef.current = step;

  const inboxShown = tab === "inbox";
  useEffect(() => {
    if (!inboxShown || typeof window === "undefined") return;
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.isComposing) return;
      const key = event.key.toLowerCase();
      if (key !== "j" && key !== "k") return;
      if (isTypingTarget(event.target) || isTypingTarget(document.activeElement)) return;
      // Leave dialogs and sheets to their own keys.
      if (document.querySelector("[aria-modal='true']")) return;
      if (stepRef.current(key === "j" ? 1 : -1)) event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [inboxShown]);

  const selectedReview =
    view === "review" && current?.kind === "review"
      ? reviews.find((r) => r.review_id === current.id) ?? null
      : null;
  const selectedPrivateDraft =
    view === "private" && current?.kind === "private"
      ? privateDrafts.find((d) => d.review_id === current.id) ?? null
      : null;
  const selectedInboxThread =
    view === "conversations" && current?.kind === "conversation" ? current.threadId : null;

  const inboxDetail = selectedReview ? (
    <>
      <div className="ux-detail-header">
        <div className="ux-detail-heading">
          <h3>Review Draft</h3>
          <p className="ux-detail-subtitle">
            {`Prepared by ${agentName(selectedReview.reviewer_agent_id)}. `}
            This is exactly what the person who asked will receive if you approve it.
          </p>
        </div>
        {!selectedReview.content_available ? (
          <span className="pill pill--danger">Access held</span>
        ) : selectedReview.hold_reason ? (
          <span className="pill pill--danger">Needs editing</span>
        ) : (
          <span className="pill pill--warning">Ready to review</span>
        )}
      </div>

      <div className="ux-draft-frame">
        <div className="ux-draft-frame-label">
          <span>Prepared Response</span>
          <span className="ux-draft-lock-note">Sent exactly as shown unless you edit it</span>
        </div>
        {selectedReview.content_available && selectedReview.draft_content !== null ? (
          <div className="review-draft">
            <MessageContent text={selectedReview.draft_content} />
          </div>
        ) : (
          <p className="muted" role="status">
            {selectedReview.hold_reason ?? "Response access is held."}
          </p>
        )}
      </div>
      {selectedReview.content_available && selectedReview.hold_reason && (
        <p className="error" role="status">{selectedReview.hold_reason} Choose Edit to change it.</p>
      )}

      <div className="ux-approval-panel">
        <label className="field-label" htmlFor={`scope-${selectedReview.review_id}`}>
          Reply Type
        </label>
        <select
          id={`scope-${selectedReview.review_id}`}
          value={scopes[selectedReview.review_id] ?? ""}
          onChange={(e) => setScopes({ ...scopes, [selectedReview.review_id]: e.target.value })}
        >
          <option value="">Choose what this reply is…</option>
          {selectedReview.approved_reply_scope && (
            <option value={selectedReview.approved_reply_scope}>
              {selectedReview.approved_reply_scope.replaceAll("_", " ")}
            </option>
          )}
          {REPLY_SCOPES.map((s) => (
            <option key={s.id} value={s.id}>
              {s.label}
            </option>
          ))}
        </select>
        {!selectedReview.approved_reply_scope && (
          <p className="muted small">{SUBSTANTIVE_UNAVAILABLE}</p>
        )}
        <div className="review-actions">
          <button
            type="button"
            className="primary"
            disabled={!selectedReview.content_available || Boolean(selectedReview.hold_reason)
              || !scopes[selectedReview.review_id]}
            onClick={() => decide(selectedReview, true)}
          >
            Approve &amp; send
          </button>
          <button
            type="button"
            className="secondary"
            disabled={!selectedReview.content_available}
            onClick={() =>
              openConversation(() => {
                setSelectedThread(null);
                setEditingDraft(true);
                setSelectedConversation(selectedReview.review_id);
              })
            }
          >
            Edit
          </button>
          <button
            type="button"
            className="secondary danger"
            onClick={() => decide(selectedReview, false)}
          >
            Reject
          </button>
          <button
            type="button"
            className="secondary"
            onClick={() =>
              openConversation(() => {
                setSelectedThread(null);
                setEditingDraft(false);
                setSelectedConversation(selectedReview.review_id);
              })
            }
          >
            Open conversation
          </button>
        </div>
      </div>
    </>
  ) : selectedPrivateDraft ? (
    <>
      <div className="ux-detail-header">
        <div className="ux-detail-heading">
          <h3>Private Draft</h3>
          <p className="ux-detail-subtitle">
            {`Prepared by ${agentName(selectedPrivateDraft.reviewer_agent_id)} before prepared replies went to review. `}
            It was never sent and can't be approved. New prepared replies appear in Needs Review.
          </p>
        </div>
        <span className="pill">Private draft</span>
      </div>
      <div className="ux-draft-frame">
        <div className="ux-draft-frame-label">
          <span>Prepare-Only Notes</span>
          <span className="ux-draft-lock-note">Never sent</span>
        </div>
        <div className="review-draft">
          <MessageContent text={selectedPrivateDraft.draft_content} />
        </div>
      </div>
    </>
  ) : selectedInboxThread ? (
    <HumanConversation key={selectedInboxThread} threadId={selectedInboxThread} onChanged={refreshInbox} />
  ) : view === "private" ? (
    <EmptyState icon={<Lock size={22} />} title="No private drafts">
      Prepared replies now appear in Needs Review, where you can approve, edit or reject them.
    </EmptyState>
  ) : view === "conversations" ? (
    <EmptyState icon={<MessagesSquare size={22} />} title="No conversations yet">
      Conversations start when someone contacts one of your published agents.
    </EmptyState>
  ) : (
    <EmptyState icon={<CheckCircle2 size={22} />} title="You're all caught up">
      Responses your agent prepares that need a lawyer&apos;s approval will appear here.
    </EmptyState>
  );

  const activeProfile = profiles.find((p) => p.id === activeProfileId) ?? profiles[0] ?? null;
  const activeFirmId = activeProfile?.organisation_id ?? undefined;
  const resolvedOrgId = selectedFirmId || activeFirmId || firms[0]?.id || "";
  const activeFirm = firms.find((f) => f.id === resolvedOrgId) ?? null;
  const canEditOrgBudget = activeFirm
    ? activeFirm.permissions.includes("manage_budget")
    : true;

  const viewMeta = INBOX_VIEWS.find((v) => v.id === view) ?? INBOX_VIEWS[0];

  const inbox = (
    <div className="ux-console ux-inbox" onPointerDownCapture={holdView} onKeyDownCapture={holdView}>
      <div
        className="ux-inbox-layout"
        data-view-kind={isSplitView ? "split" : "queue"}
        data-mobile-view={isSplitView ? mobileView : "list"}
      >
        <nav className="ux-inbox-views" aria-label="Inbox views">
          <div className="ux-inbox-views-head">
            <button
              type="button"
              className="link-btn ux-refresh"
              aria-label="Refresh inbox"
              onClick={() => void refreshInbox()}
            >
              <RefreshCw size={14} aria-hidden="true" /> Refresh
            </button>
          </div>
          <ul className="ux-inbox-view-list">
            {INBOX_VIEWS.filter((v) => v.id !== "private" || view === "private" || (viewCounts.private ?? 0) > 0).map((v) => {
              const count = viewCounts[v.id] ?? 0;
              return (
                <li key={v.id}>
                  <button
                    type="button"
                    className="ux-inbox-view"
                    aria-current={v.id === view ? "true" : undefined}
                    onClick={() => chooseView(v.id)}
                  >
                    {v.icon}
                    <span className="ux-inbox-view-label">{titleCase(v.label)}</span>
                    {count > 0 && (
                      <>
                        <span className="tab-count" aria-hidden="true">
                          {count}
                        </span>
                        <span className="sr-only">{`, ${v.countLabel(count)}`}</span>
                      </>
                    )}
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>

        {isSplitView && (
          <aside className="ux-inbox-pane" aria-label={titleCase(viewMeta.label)}>
            <div className="ux-inbox-toolbar">
              <h3>{titleCase(viewMeta.label)}</h3>
            </div>
            <p className="ux-inbox-lede">{SPLIT_VIEW_LEDE[view]}</p>
            {viewEntries.length === 0 ? (
              <p className="ux-inbox-empty-group">{SPLIT_VIEW_EMPTY[view]}</p>
            ) : view === "review" ? (
              <div className="ux-inbox-list">
                {reviews.map((r) => (
                  <button
                    type="button"
                    key={r.review_id}
                    className="ux-inbox-item"
                    aria-current={isCurrent({ kind: "review", id: r.review_id }) || undefined}
                    onClick={() => selectItem({ kind: "review", id: r.review_id })}
                  >
                    <span className="ux-inbox-item-top">
                      <span className="ux-inbox-item-title">{r.subject ? `“${r.subject}”` : "Enquiry"}</span>
                      {!r.content_available ? (
                        <span className="pill pill--danger">Access held</span>
                      ) : r.hold_reason ? (
                        <span className="pill pill--danger">Needs editing</span>
                      ) : (
                        <span className="pill pill--warning">Ready to review</span>
                      )}
                    </span>
                    <span className="ux-inbox-item-preview">
                      To {agentName(r.reviewer_agent_id)}
                      {r.hold_reason ? ` · ${r.hold_reason}` : !r.content_available ? " · Response access is held." : ""}
                    </span>
                  </button>
                ))}
              </div>
            ) : view === "private" ? (
              <div className="ux-inbox-list">
                {privateDrafts.map((d) => (
                  <button
                    type="button"
                    key={d.review_id}
                    className="ux-inbox-item"
                    aria-current={isCurrent({ kind: "private", id: d.review_id }) || undefined}
                    onClick={() => selectItem({ kind: "private", id: d.review_id })}
                  >
                    <span className="ux-inbox-item-top">
                      <span className="ux-inbox-item-title">{agentName(d.reviewer_agent_id)}</span>
                      <span className="pill">Private draft</span>
                    </span>
                    <span className="ux-inbox-item-preview">{firstSentence(d.draft_content)}</span>
                  </button>
                ))}
              </div>
            ) : (
              <div className="ux-inbox-list">
                {inboxConversations.map(({ item: c, human }) => {
                  const name = conversationTitle(c);
                  const when = formatActivityTime(c.updated_at);
                  return (
                    <button
                      type="button"
                      key={c.thread_id}
                      className="ux-inbox-item"
                      aria-current={isCurrent({ kind: "conversation", threadId: c.thread_id }) || undefined}
                      onClick={() => selectItem({ kind: "conversation", threadId: c.thread_id })}
                    >
                      <span className="ux-inbox-item-top">
                        <span className="ux-inbox-item-title">{name}</span>
                        {human && <span className="pill pill--info">Human control</span>}
                      </span>
                      <span className="ux-inbox-item-preview">
                        {c.agent_display_name && <>To {c.agent_display_name}</>}
                        {c.agent_display_name && when && " · "}
                        {when && <>Last activity {when}</>}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </aside>
        )}

        {isSplitView && (
          <section className="ux-detail-pane" aria-label="Selected item details">
            <div className="ux-detail-nav">
              <button
                type="button"
                className="secondary ux-mobile-back"
                onClick={() => setMobileView("list")}
              >
                Back to inbox
              </button>
              {current && (
                <div className="ux-item-pager" role="group" aria-label="Move between items">
                  <span className="ux-item-pager-position" aria-live="polite">
                    <span className="num">{position + 1}</span> of <span className="num">{viewEntries.length}</span>
                  </span>
                  <button
                    type="button"
                    className="icon-btn"
                    aria-label="Previous item"
                    aria-keyshortcuts="K"
                    title="Previous item (K)"
                    disabled={position <= 0}
                    onClick={() => step(-1)}
                  >
                    <ChevronLeft size={16} aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    className="icon-btn"
                    aria-label="Next item"
                    aria-keyshortcuts="J"
                    title="Next item (J)"
                    disabled={position >= viewEntries.length - 1}
                    onClick={() => step(1)}
                  >
                    <ChevronRight size={16} aria-hidden="true" />
                  </button>
                </div>
              )}
            </div>
            {inboxDetail}
          </section>
        )}

        {/* Each queue keeps its own list and decisions. All three stay mounted
            (hidden when another view is open) so their counts stay current. */}
        <div className="ux-inbox-queue" hidden={view !== "held"}>
          <HeldAssessmentsSection
            version={inboxVersion}
            onCount={reportHeld}
            onChanged={() => void refreshInbox()}
          />
        </div>
        <div className="ux-inbox-queue" hidden={view !== "screening"}>
          <ScreeningInbox version={inboxVersion} embedded onCount={reportScreening} />
        </div>
        <div className="ux-inbox-queue" hidden={view !== "consultation"}>
          <ConsultationInbox
            version={inboxVersion}
            embedded
            onCount={reportConsultation}
            onDecided={() => void refreshInbox()}
          />
        </div>
      </div>
    </div>
  );

  const conversationsPanel = (
    <div className="conversations-layout">
      <section className="console-step conversations-list-panel">
        {humanConversations.length > 0 && (
          <>
            <h2>{titleCase("Under your control")}</h2>
            <div className="conversation-list">
              {inboxConversations.filter(({ human }) => human).map(({ item: c }) => (
                <ConversationButton
                  key={c.thread_id}
                  item={c}
                  humanControlled
                  selected={selectedThread === c.thread_id}
                  onOpen={() => {
                    setSelectedConversation(null);
                    setSelectedThread(c.thread_id);
                  }}
                />
              ))}
            </div>
          </>
        )}
        {(humanConversations.length === 0 || otherConversations.length > 0) && (
          <h2>{titleCase(humanConversations.length > 0 ? "Other conversations" : "All conversations")}</h2>
        )}
        {conversationCount === 0 ? (
          <EmptyState icon={<MessagesSquare size={22} />} title="No conversations yet">
            Conversations start when someone contacts one of your published agents.
          </EmptyState>
        ) : otherConversations.length === 0 ? null : (
          <div className="conversation-list">
            {otherConversations.map((c) => (
              <ConversationButton
                key={c.thread_id}
                item={c}
                selected={selectedThread === c.thread_id}
                onOpen={() => {
                  setSelectedConversation(null);
                  setSelectedThread(c.thread_id);
                }}
              />
            ))}
          </div>
        )}
      </section>
      <div className="conversation-detail">
        {selectedDetail ?? (
          <EmptyState icon={<MessageSquareText size={22} />} title="Choose a conversation">
            Open a conversation to read it, take over from your agent, or hand it back.
          </EmptyState>
        )}
      </div>
    </div>
  );

  const referralsPanel = (
    <div className="ux-console">
      {profiles.length > 1 && (
        <div className="console-step">
          <label className="field-label" htmlFor="console-referrals-profile">
            Acting for
          </label>
          <select
            id="console-referrals-profile"
            value={activeProfile?.id ?? ""}
            onChange={(e) => setActiveProfileId(e.target.value)}
          >
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>
                {p.display_name}
              </option>
            ))}
          </select>
        </div>
      )}
      <ProfessionalReferralsPanel profileId={activeProfile?.id ?? ""} />
    </div>
  );

  return (
    <div className="console">
      {/* One title per page: the section's own name, as the sidebar says it
          (ChatGPT's settings work the same way). Each section keeps one line
          on what it is for. */}
      <PageHeader title={PRACTICE_TITLES[tab] ?? "Your practice"} />
      <Tabs
        label="Your practice"
        listOnNarrowOnly={sectionsInSidebar}
        selected={tab}
        onSelect={setTab}
        tabs={[
          {
            id: "inbox",
            label: "Inbox",
            icon: <Inbox size={16} aria-hidden="true" />,
            count: reviews.length,
            countLabel: `${reviews.length} awaiting review`,
            panel: section("inbox", inbox),
          },
          {
            id: "agent",
            label: "Client Agents",
            icon: <Bot size={16} aria-hidden="true" />,
            panel: section("agent", <ProfessionalBuilder show="agent" />),
          },
          {
            id: "legal_agents",
            label: "Legal Work",
            icon: <Scale size={16} aria-hidden="true" />,
            panel: section("legal_agents", (
              <LegalAgentsPanel
                firmId={activeFirmId}
                profileId={activeProfile?.id}
                onChanged={refreshInbox}
              />
            )),
          },
          {
            id: "conversations",
            label: "Conversations",
            icon: <MessagesSquare size={16} aria-hidden="true" />,
            count: conversationCount,
            countLabel: `${conversationCount} conversations`,
            panel: section("conversations", conversationsPanel),
          },
          {
            id: "connections",
            label: "Connections",
            icon: <Handshake size={16} aria-hidden="true" />,
            panel: section("connections", <ConnectionsPanel />),
          },
          {
            id: "referrals",
            label: "Referrals",
            icon: <Send size={16} aria-hidden="true" />,
            panel: section("referrals", referralsPanel),
          },
          {
            id: "billing",
            label: "Billing",
            icon: <Receipt size={16} aria-hidden="true" />,
            panel: section("billing", (
              <BillingConsolePanel
                profiles={profiles.length > 0 ? profiles : undefined}
                onChanged={refreshInbox}
              />
            )),
          },
          {
            id: "team",
            label: "Team",
            icon: <Users size={16} aria-hidden="true" />,
            panel: section("team", (
              <div className="ux-console">
                <ProfessionalBuilder show="team" />
                {resolvedOrgId && (
                  <section
                    className="console-step"
                    aria-label="Organisation usage and budgets"
                    data-testid="org-usage-budgets-section"
                  >
                    {firms.length > 1 && (
                      <label className="field-label" htmlFor="console-budget-firm">
                        Organisation
                        <select
                          id="console-budget-firm"
                          value={resolvedOrgId}
                          onChange={(e) => setSelectedFirmId(e.target.value)}
                        >
                          {firms.map((f) => (
                            <option key={f.id} value={f.id}>
                              {f.name}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                    <UsageBudgetsPanel
                      key={resolvedOrgId}
                      scope="organisation"
                      organisationId={resolvedOrgId}
                      canEdit={canEditOrgBudget}
                    />
                  </section>
                )}
              </div>
            )),
          },
        ]}
      />
    </div>
  );
}
