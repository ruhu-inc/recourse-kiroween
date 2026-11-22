import { friendlyError } from "../lib/errors";
import { ScreeningInbox } from "./Disclosures";
import { PageHeader } from "./PageHeader";
import { ConsultationInbox } from "./ConsultationInbox";
import { useCallback, useEffect, useState } from "react";
import { ProfessionalBuilder } from "./ProfessionalBuilder";
import { HumanConversation } from "./HumanConversation";
import { ConnectionsPanel } from "./ConnectionsPanel";
import { LegalAgentsPanel } from "./LegalAgentsPanel";
import { BillingConsolePanel } from "./BillingConsolePanel";
import { ProfessionalReferralsPanel } from "./ReferralsPanel";
import { SharedDocReader } from "./SharedDocReader";
import { UsageBudgetsPanel } from "./UsageBudgetsPanel";
import { Avatar } from "./Avatar";
import { EmptyState } from "./EmptyState";
import { MessageContent } from "./MessageContent";
import { Tabs } from "./Tabs";
import { useToast } from "./Toast";
import { Bot, CheckCircle2, Clock, FileText, Handshake, Inbox, MessageSquareText, MessagesSquare, Receipt, RefreshCw, Scale, Send, Users } from "lucide-react";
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
}: {
  version: number;
  onChanged?: () => void;
}) {
  const [items, setItems] = useState<HeldAssessmentReviewSummary[]>([]);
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
    }
  }, []);

  useEffect(() => {
    void loadList();
  }, [loadList, version]);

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

  if (items.length === 0) return null;

  return (
    <section
      className="console-step ux-inbox-section"
      aria-label="Held assessments"
      data-testid="held-assessments-section"
    >
      <div className="console-step-head">
        <h2>
          Held assessments <span className="num">({items.length})</span>
        </h2>
        <button
          type="button"
          className="link-btn ux-refresh"
          aria-label="Refresh held assessments"
          onClick={() => void loadList()}
        >
          <RefreshCw size={14} aria-hidden="true" /> Refresh
        </button>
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
                    <span className="ux-draft-lock-note">Read-only · sent exactly as shown</span>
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

function resolveSelection(
  current: InboxSelection | null,
  reviews: ReviewItem[],
  privateDrafts: PrivateDraftItem[],
  humanConversations: Array<ConversationListItem & { review_id: string | null }>,
  conversations: ConversationListItem[],
): InboxSelection | null {
  if (current) {
    if (current.kind === "review" && reviews.some((r) => r.review_id === current.id)) {
      return current;
    }
    if (current.kind === "private" && privateDrafts.some((d) => d.review_id === current.id)) {
      return current;
    }
    if (
      current.kind === "conversation" &&
      (humanConversations.some((c) => c.thread_id === current.threadId) ||
        conversations.some((c) => c.thread_id === current.threadId))
    ) {
      return current;
    }
  }
  if (reviews.length > 0) return { kind: "review", id: reviews[0].review_id };
  if (privateDrafts.length > 0) return { kind: "private", id: privateDrafts[0].review_id };
  if (humanConversations.length > 0) return { kind: "conversation", threadId: humanConversations[0].thread_id };
  if (conversations.length > 0) return { kind: "conversation", threadId: conversations[0].thread_id };
  return null;
}

// Which agent received it and when it last changed: enough to tell
// conversations apart without listing client or matter details.
function ConversationButton({ item, index, onOpen, selected = false, humanControlled = false }: {
  item: ConversationListItem;
  index: number;
  onOpen: () => void;
  selected?: boolean;
  humanControlled?: boolean;
}) {
  const when = formatActivityTime(item.updated_at);
  const name = item.agent_display_name ?? `Conversation ${index + 1}`;
  return (
    <button type="button" className="secondary conversation-row" aria-current={selected || undefined} onClick={onOpen}>
      <Avatar kind="agent" name={name} seed={item.agent_display_name ?? item.thread_id} size="md" />
      <span className="conversation-text">
        <span className="ux-conversation-row-meta">
          <span className="conversation-name">
            {name}
            {item.agent_handle && <span className="agent-handle">@{item.agent_handle}</span>}
          </span>
          {humanControlled && (
            <span className="ux-status-badge ux-status-badge--human">Human control</span>
          )}
        </span>
        {when && <span className="conversation-time">Last activity {when}</span>}
      </span>
    </button>
  );
}

// The professional side: create a profile, verify, configure and publish an
// agent, and work a review inbox. Everything drives the real endpoints — a
// published config is what the firm agent reasons over (no canned behaviour).
export function ProfessionalConsole({ startTab = "inbox", tab: shownTab, onTabChange, onChanged }: {
  startTab?: string;
  // When the app's navigation picks the tab, it passes it here.
  tab?: string;
  onTabChange?: (tab: string) => void;
  // Lets the navigation update its "awaiting review" count.
  onChanged?: () => void;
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
  const [conversations, setConversations] = useState<ConversationListItem[]>([]);
  const [selectedThread, setSelectedThread] = useState<string | null>(null);
  const [selection, setSelection] = useState<InboxSelection | null>(null);
  const [mobileView, setMobileView] = useState<"list" | "detail">("list");
  const [showInboxSharedDocs, setShowInboxSharedDocs] = useState(false);
  const [showConvSharedDocs, setShowConvSharedDocs] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [scopes, setScopes] = useState<Record<string, string>>({});
  const notify = useToast();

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
      setSelection((current) =>
        resolveSelection(current, r.reviews, nextPrivateDrafts, held.conversations, threads.conversations),
      );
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
    try {
      if (approve) {
        if (!review.content_available || review.draft_content === null) {
          setError(review.hold_reason ?? "This response is not available for approval.");
          return;
        }
        const scope = scopes[review.review_id];
        if (!scope) {
          setError("Choose what this reply is for before sending.");
          return;
        }
        await api.approveReview(review.review_id, review.draft_content, scope);
        notify({ tone: "success", message: "Reply approved and sent." });
      } else {
        await api.rejectReview(review.review_id);
        notify({ tone: "info", message: "Draft rejected. Nothing was sent." });
      }
      await refreshInbox();
    } catch (e) {
      setError(friendlyError(e));
    }
  }

  const [ownTab, setOwnTab] = useState(startTab);
  const tab = shownTab ?? ownTab;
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

  const conversationCount = humanConversations.length + conversations.length;
  const selectedDetail = selectedThread ? (
    <HumanConversation key={selectedThread} threadId={selectedThread} onChanged={refreshInbox} />
  ) : selectedConversation ? (
    <HumanConversation key={selectedConversation} reviewId={selectedConversation} onChanged={refreshInbox} />
  ) : null;

  const selectedReview =
    selection?.kind === "review" ? reviews.find((r) => r.review_id === selection.id) ?? null : null;
  const selectedPrivateDraft =
    selection?.kind === "private" ? privateDrafts.find((d) => d.review_id === selection.id) ?? null : null;
  const selectedInboxThread = selection?.kind === "conversation" ? selection.threadId : null;

  const inboxDetail = selectedReview ? (
    <>
      <div className="ux-detail-header">
        <div className="ux-detail-heading">
          <h3>Review draft</h3>
          <p className="ux-detail-subtitle">
            This is exactly what the person who asked will receive if you approve it.
          </p>
        </div>
        {selectedReview.content_available ? (
          <span className="pill pill--warning">Ready to review</span>
        ) : (
          <span className="pill pill--danger">Access held</span>
        )}
      </div>

      <div className="ux-draft-frame">
        <div className="ux-draft-frame-label">
          <span>Prepared response</span>
          <span className="ux-draft-lock-note">Read-only · sent exactly as shown</span>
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

      <div className="ux-approval-panel">
        <label className="field-label" htmlFor={`scope-${selectedReview.review_id}`}>
          This reply is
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
            disabled={!selectedReview.content_available || !scopes[selectedReview.review_id]}
            onClick={() => decide(selectedReview, true)}
          >
            Approve &amp; send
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
          <h3>Private draft</h3>
          <p className="ux-detail-subtitle">
            Prepared under your prepare-only policy. These are never sent to the person who asked and cannot be approved.
          </p>
        </div>
        <span className="pill">Private draft</span>
      </div>
      <div className="ux-draft-frame">
        <div className="ux-draft-frame-label">
          <span>Prepare-only notes</span>
          <span className="ux-draft-lock-note">Never sent</span>
        </div>
        <div className="review-draft">
          <MessageContent text={selectedPrivateDraft.draft_content} />
        </div>
      </div>
    </>
  ) : selectedInboxThread ? (
    <HumanConversation key={selectedInboxThread} threadId={selectedInboxThread} onChanged={refreshInbox} />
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
  const recipientAgentId = activeProfile?.agent_id ?? "";

  const inbox = (
    <div className="ux-console">
      {/* Most urgent first: deadline-bound assessments, then reply drafts,
          then requests that wait on a conflict or consultation decision. */}
      <HeldAssessmentsSection version={inboxVersion} onChanged={() => void refreshInbox()} />
      <div className="ux-console-split" data-mobile-view={mobileView}>
        <aside className="ux-inbox-pane" aria-label="Review inbox">
          <div className="ux-inbox-toolbar">
            <h2>Review inbox</h2>
            <button
              type="button"
              className="link-btn ux-refresh"
              aria-label="Refresh review inbox"
              onClick={refreshInbox}
            >
              <RefreshCw size={14} aria-hidden="true" /> Refresh
            </button>
          </div>
          <p className="ux-inbox-lede">Replies your agents prepared, waiting for your approval.</p>

          <section className="ux-inbox-group" aria-label="Needs your review">
            <div className="ux-inbox-group-head">
              <h3 className="ux-inbox-group-title">{`Needs your review (${reviews.length})`}</h3>
            </div>
            {reviews.length === 0 ? (
              <p className="ux-inbox-empty-group">No drafts awaiting approval.</p>
            ) : (
              <div className="ux-inbox-list">
                {reviews.map((r, index) => {
                  const active = selection?.kind === "review" && selection.id === r.review_id;
                  return (
                    <button
                      type="button"
                      key={r.review_id}
                      className="ux-inbox-item"
                      aria-current={active || undefined}
                      onClick={() => selectItem({ kind: "review", id: r.review_id })}
                    >
                      <span className="ux-inbox-item-top">
                        <span className="ux-inbox-item-title">{`Draft response ${index + 1}`}</span>
                        {r.content_available ? (
                          <span className="pill pill--warning">Ready to review</span>
                        ) : (
                          <span className="pill pill--danger">Access held</span>
                        )}
                      </span>
                      <span className="ux-inbox-item-preview">
                        {r.content_available && r.draft_content !== null
                          ? summarizePreview(r.draft_content)
                          : r.hold_reason ?? "Response access is held."}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </section>

          <section className="ux-inbox-group" aria-label="Private drafts">
            <div className="ux-inbox-group-head">
              <h3 className="ux-inbox-group-title">{`Private drafts (${privateDrafts.length})`}</h3>
            </div>
            {privateDrafts.length > 0 && (
              <p className="ux-inbox-group-note">
                Prepared under your prepare-only policy. These are never sent to the person who asked and cannot be approved.
              </p>
            )}
            {privateDrafts.length === 0 ? (
              <p className="ux-inbox-empty-group">No prepare-only drafts.</p>
            ) : (
              <div className="ux-inbox-list">
                {privateDrafts.map((d, index) => {
                  const active = selection?.kind === "private" && selection.id === d.review_id;
                  return (
                    <button
                      type="button"
                      key={d.review_id}
                      className="ux-inbox-item"
                      aria-current={active || undefined}
                      onClick={() => selectItem({ kind: "private", id: d.review_id })}
                    >
                      <span className="ux-inbox-item-top">
                        <span className="ux-inbox-item-title">{`Private draft ${index + 1}`}</span>
                        <span className="pill">Private draft</span>
                      </span>
                      <span className="ux-inbox-item-preview">{d.draft_content}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </section>

          <section className="ux-inbox-group" aria-label="Conversations">
            <div className="ux-inbox-group-head">
              <h3 className="ux-inbox-group-title">{`Conversations (${conversationCount})`}</h3>
            </div>
            {conversationCount === 0 ? (
              <p className="ux-inbox-empty-group">No active conversations.</p>
            ) : (
              <div className="ux-inbox-list">
                {humanConversations.map((c, index) => {
                  const active = selection?.kind === "conversation" && selection.threadId === c.thread_id;
                  const name = c.agent_display_name ?? `Conversation ${index + 1}`;
                  const when = formatActivityTime(c.updated_at);
                  return (
                    <button
                      type="button"
                      key={`human-${c.thread_id}`}
                      className="ux-inbox-item"
                      aria-current={active || undefined}
                      onClick={() => selectItem({ kind: "conversation", threadId: c.thread_id })}
                    >
                      <span className="ux-inbox-item-top">
                        <span className="ux-inbox-item-title">{name}</span>
                        <span className="pill pill--info">Human control</span>
                      </span>
                      {when && <span className="ux-inbox-item-preview">Last activity {when}</span>}
                    </button>
                  );
                })}
                {conversations.map((c, index) => {
                  const active = selection?.kind === "conversation" && selection.threadId === c.thread_id;
                  const name = c.agent_display_name ?? `Conversation ${index + 1}`;
                  const when = formatActivityTime(c.updated_at);
                  return (
                    <button
                      type="button"
                      key={`agent-${c.thread_id}`}
                      className="ux-inbox-item"
                      aria-current={active || undefined}
                      onClick={() => selectItem({ kind: "conversation", threadId: c.thread_id })}
                    >
                      <span className="ux-inbox-item-top">
                        <span className="ux-inbox-item-title">{name}</span>
                      </span>
                      {when && <span className="ux-inbox-item-preview">Last activity {when}</span>}
                    </button>
                  );
                })}
              </div>
            )}
          </section>
        </aside>

        <section className="ux-detail-pane" aria-label="Selected item details">
          {selection && (
            <button
              type="button"
              className="secondary ux-mobile-back"
              onClick={() => setMobileView("list")}
            >
              Back to inbox
            </button>
          )}
          {inboxDetail}
          {recipientAgentId && (
            <div className="ux-detail-shared-docs">
              <button
                type="button"
                className="link-btn"
                aria-expanded={showInboxSharedDocs}
                data-testid="toggle-inbox-shared-docs"
                onClick={() => setShowInboxSharedDocs((open) => !open)}
              >
                <FileText size={14} aria-hidden="true" />{" "}
                {showInboxSharedDocs ? "Hide shared document reader" : "Inspect shared client document"}
              </button>
              {showInboxSharedDocs && (
                <SharedDocReader key={recipientAgentId} recipientAgentId={recipientAgentId} />
              )}
            </div>
          )}
        </section>
      </div>
      <ScreeningInbox version={inboxVersion} />
      <ConsultationInbox version={inboxVersion} onDecided={() => void refreshInbox()} />
    </div>
  );

  const conversationsPanel = (
    <div className="conversations-layout">
      <section className="console-step conversations-list-panel">
        {humanConversations.length > 0 && (
          <>
            <h2>Under your control</h2>
            <div className="conversation-list">
              {humanConversations.map((c, index) => (
                <ConversationButton
                  key={c.thread_id}
                  item={c}
                  index={index}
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
        <h2>All conversations</h2>
        {conversations.length === 0 ? (
          <EmptyState icon={<MessagesSquare size={22} />} title="No conversations yet">
            Conversations start when someone contacts one of your published agents.
          </EmptyState>
        ) : (
          <div className="conversation-list">
            {conversations.map((c, index) => (
              <ConversationButton
                key={c.thread_id}
                item={c}
                index={index}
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
        {selectedDetail && recipientAgentId && (
          <div className="ux-detail-shared-docs">
            <button
              type="button"
              className="secondary"
              aria-expanded={showConvSharedDocs}
              data-testid="toggle-conversation-shared-docs"
              onClick={() => setShowConvSharedDocs((open) => !open)}
            >
              <FileText size={14} aria-hidden="true" />{" "}
              {showConvSharedDocs ? "Hide shared document reader" : "Inspect shared client document"}
            </button>
            {showConvSharedDocs && (
              <SharedDocReader key={`conv-${recipientAgentId}`} recipientAgentId={recipientAgentId} />
            )}
          </div>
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
      <PageHeader title="Your practice">
        Your agents, the work they prepare for your review, and the referrals,
        billing and team around them.
      </PageHeader>
      <Tabs
        label="Your practice"
        selected={tab}
        onSelect={setTab}
        tabs={[
          {
            id: "inbox",
            label: "Inbox",
            icon: <Inbox size={16} aria-hidden="true" />,
            count: reviews.length,
            countLabel: `${reviews.length} awaiting review`,
            panel: inbox,
          },
          {
            id: "agent",
            label: "Agents",
            icon: <Bot size={16} aria-hidden="true" />,
            panel: <ProfessionalBuilder show="agent" />,
          },
          {
            id: "legal_agents",
            label: "Legal agents",
            icon: <Scale size={16} aria-hidden="true" />,
            panel: (
              <LegalAgentsPanel
                firmId={activeFirmId}
                profileId={activeProfile?.id}
                onChanged={refreshInbox}
              />
            ),
          },
          {
            id: "conversations",
            label: "Conversations",
            icon: <MessagesSquare size={16} aria-hidden="true" />,
            count: conversationCount,
            countLabel: `${conversationCount} conversations`,
            panel: conversationsPanel,
          },
          {
            id: "connections",
            label: "Connections",
            icon: <Handshake size={16} aria-hidden="true" />,
            panel: <ConnectionsPanel />,
          },
          {
            id: "referrals",
            label: "Referrals",
            icon: <Send size={16} aria-hidden="true" />,
            panel: referralsPanel,
          },
          {
            id: "billing",
            label: "Billing",
            icon: <Receipt size={16} aria-hidden="true" />,
            panel: (
              <BillingConsolePanel
                profiles={profiles.length > 0 ? profiles : undefined}
                onChanged={refreshInbox}
              />
            ),
          },
          {
            id: "team",
            label: "Team",
            icon: <Users size={16} aria-hidden="true" />,
            panel: (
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
            ),
          },
        ]}
      />
    </div>
  );
}
