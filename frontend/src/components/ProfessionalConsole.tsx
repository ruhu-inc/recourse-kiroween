import { ScreeningInbox } from "./Disclosures";
import { ConsultationInbox } from "./ConsultationInbox";
import { useEffect, useState } from "react";
import { ProfessionalBuilder } from "./ProfessionalBuilder";
import { HumanConversation } from "./HumanConversation";
import { ConnectionsPanel } from "./ConnectionsPanel";
import { LegalAgentsPanel } from "./LegalAgentsPanel";
import { BillingConsolePanel } from "./BillingConsolePanel";
import { ProfessionalReferralsPanel } from "./ReferralsPanel";
import { Avatar } from "./Avatar";
import { EmptyState } from "./EmptyState";
import { MessageContent } from "./MessageContent";
import { Tabs } from "./Tabs";
import { useToast } from "./Toast";
import { Bot, CheckCircle2, Handshake, Inbox, MessageSquareText, MessagesSquare, Receipt, Scale, Send, Users } from "lucide-react";
import {
  api,
  REPLY_SCOPES,
  SUBSTANTIVE_UNAVAILABLE,
  type ConversationListItem,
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
  const [activeProfileId, setActiveProfileId] = useState<string>("");
  const [reviews, setReviews] = useState<ReviewItem[]>([]);
  const [privateDrafts, setPrivateDrafts] = useState<PrivateDraftItem[]>([]);
  const [humanConversations, setHumanConversations] = useState<Array<ConversationListItem & { review_id: string | null }>>([]);
  const [selectedConversation, setSelectedConversation] = useState<string | null>(null);
  const [conversations, setConversations] = useState<ConversationListItem[]>([]);
  const [selectedThread, setSelectedThread] = useState<string | null>(null);
  const [selection, setSelection] = useState<InboxSelection | null>(null);
  const [mobileView, setMobileView] = useState<"list" | "detail">("list");
  const [error, setError] = useState<string | null>(null);
  const [scopes, setScopes] = useState<Record<string, string>>({});
  const notify = useToast();

  useEffect(() => {
    if (error) notify({ tone: "error", message: error });
  }, [error, notify]);

  async function refreshInbox() {
    try {
      const [r, held, threads, loadedProfiles] = await Promise.all([
        api.reviewInbox(),
        api.humanConversations(),
        api.professionalConversations(),
        typeof api.myProfiles === "function"
          ? api.myProfiles().catch(() => [] as Profile[])
          : Promise.resolve([] as Profile[]),
      ]);
      const nextPrivateDrafts = r.private_drafts ?? [];
      setInboxVersion((value) => value + 1);
      setProfiles(loadedProfiles);
      setActiveProfileId((prev) =>
        loadedProfiles.some((p) => p.id === prev) ? prev : (loadedProfiles[0]?.id ?? ""),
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
      setError(String(e));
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
      setError(String(e));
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
            Review the formatted response below exactly as it will be delivered to the client.
          </p>
        </div>
        {selectedReview.content_available ? (
          <span className="ux-status-badge ux-status-badge--ready">Ready to review</span>
        ) : (
          <span className="ux-status-badge ux-status-badge--held">Access held</span>
        )}
      </div>

      <div className="ux-draft-frame">
        <div className="ux-draft-frame-label">
          <span>Prepared response</span>
          <span className="ux-draft-lock-note">Hash-locked · read-only</span>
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
          <option value="">Choose a scope…</option>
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
        <span className="ux-status-badge ux-status-badge--private">Private draft</span>
      </div>
      <div className="ux-draft-frame">
        <div className="ux-draft-frame-label">
          <span>Prepare-only notes</span>
          <span className="ux-draft-lock-note">Not sent to client</span>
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

  const inbox = (
    <div className="ux-console">
      <ScreeningInbox version={inboxVersion} />
      <ConsultationInbox version={inboxVersion} onDecided={() => void refreshInbox()} />
      <div className="ux-console-split" data-mobile-view={mobileView}>
        <aside className="ux-inbox-pane" aria-label="Review inbox">
          <div className="ux-inbox-toolbar">
            <h2>Review inbox</h2>
            <button type="button" className="link-btn" onClick={refreshInbox}>
              Refresh
            </button>
          </div>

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
                          <span className="ux-status-badge ux-status-badge--ready">Ready to review</span>
                        ) : (
                          <span className="ux-status-badge ux-status-badge--held">Access held</span>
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
                        <span className="ux-status-badge ux-status-badge--private">Private draft</span>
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
                        <span className="ux-status-badge ux-status-badge--human">Human control</span>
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
        </section>
      </div>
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
      </div>
    </div>
  );

  const activeProfile = profiles.find((p) => p.id === activeProfileId) ?? profiles[0] ?? null;
  const activeFirmId = activeProfile?.organisation_id ?? undefined;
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
      <header className="console-header">
        <h1>Your practice</h1>
        <p className="muted">
          Create agents that act for you or your firm by talking them through your work,
          review what they prepare, manage referrals and billing, and organize your team.
        </p>
      </header>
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
            label: "Legal Agents",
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
            panel: <ProfessionalBuilder show="team" />,
          },
        ]}
      />
    </div>
  );
}
