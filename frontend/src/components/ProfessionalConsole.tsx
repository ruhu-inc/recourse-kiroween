import { ScreeningInbox } from "./Disclosures";
import { useEffect, useState } from "react";
import { ProfessionalBuilder } from "./ProfessionalBuilder";
import { HumanConversation } from "./HumanConversation";
import { ConnectionsPanel } from "./ConnectionsPanel";
import { Avatar } from "./Avatar";
import { EmptyState } from "./EmptyState";
import { Tabs } from "./Tabs";
import { useToast } from "./Toast";
import { Bot, CheckCircle2, Handshake, Inbox, MessageSquareText, MessagesSquare, Users } from "lucide-react";
import {
  api,
  REPLY_SCOPES,
  SUBSTANTIVE_UNAVAILABLE,
  type ConversationListItem,
  type PrivateDraftItem,
  type ReviewItem,
} from "../lib/api";

// Which agent received it and when it last changed: enough to tell
// conversations apart without listing client or matter details.
function ConversationButton({ item, index, onOpen, selected = false }: {
  item: ConversationListItem; index: number; onOpen: () => void; selected?: boolean;
}) {
  const when = item.updated_at ? new Date(item.updated_at).toLocaleString(undefined, {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  }) : null;
  const name = item.agent_display_name ?? `Conversation ${index + 1}`;
  return <button className="secondary conversation-row" aria-current={selected || undefined} onClick={onOpen}>
    <Avatar kind="agent" name={name} seed={item.agent_display_name ?? item.thread_id} size="md" />
    <span className="conversation-text">
      <span className="conversation-name">{name}{item.agent_handle && <span className="agent-handle">@{item.agent_handle}</span>}</span>
      {when && <span className="conversation-time">Last activity {when}</span>}
    </span>
  </button>;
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
  const [reviews, setReviews] = useState<ReviewItem[]>([]);
  const [privateDrafts, setPrivateDrafts] = useState<PrivateDraftItem[]>([]);
  const [humanConversations, setHumanConversations] = useState<Array<ConversationListItem & { review_id: string | null }>>([]);
  const [selectedConversation, setSelectedConversation] = useState<string | null>(null);
  const [conversations, setConversations] = useState<ConversationListItem[]>([]);
  const [selectedThread, setSelectedThread] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [scopes, setScopes] = useState<Record<string, string>>({});
  const notify = useToast();
  useEffect(() => {
    if (error) notify({ tone: "error", message: error });
  }, [error, notify]);

  async function refreshInbox() {
    try {
      const [r, held, threads] = await Promise.all([
        api.reviewInbox(), api.humanConversations(), api.professionalConversations(),
      ]);
      setInboxVersion(value => value + 1);
      setReviews(r.reviews);
      setPrivateDrafts(r.private_drafts ?? []);
      setHumanConversations(held.conversations);
      setConversations(threads.conversations);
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
  const setTab = (next: string) => { setOwnTab(next); onTabChange?.(next); };
  const openConversation = (open: () => void) => { open(); setTab("conversations"); };
  const conversationCount = humanConversations.length + conversations.length;
  const selectedDetail = selectedThread ? <HumanConversation key={selectedThread}
    threadId={selectedThread} onChanged={refreshInbox} />
    : selectedConversation ? <HumanConversation key={selectedConversation}
      reviewId={selectedConversation} onChanged={refreshInbox} /> : null;

  const inbox = <>
    <ScreeningInbox version={inboxVersion} />
    <section className="console-step">
      <div className="console-step-head">
        <h2>Review inbox</h2>
        <button className="link-btn" onClick={refreshInbox}>
          Refresh
        </button>
      </div>
      {reviews.length === 0 ? (
        <EmptyState icon={<CheckCircle2 size={22} />} title="You're all caught up">
          Responses your agent prepares that need a lawyer's approval will appear here.
        </EmptyState>
      ) : (
        reviews.map((r) => (
          <div key={r.review_id} className="review-card">
            {r.content_available
              ? <div className="review-draft">{r.draft_content}</div>
              : <p className="muted" role="status">{r.hold_reason ?? "Response access is held."}</p>}
            <label className="field-label" htmlFor={`scope-${r.review_id}`}>This reply is</label>
            <select id={`scope-${r.review_id}`} value={scopes[r.review_id] ?? ""}
              onChange={(e) => setScopes({ ...scopes, [r.review_id]: e.target.value })}>
              <option value="">Choose a scope…</option>
              {r.approved_reply_scope && <option value={r.approved_reply_scope}>{r.approved_reply_scope.replaceAll("_", " ")}</option>}
              {REPLY_SCOPES.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
            </select>
            {!r.approved_reply_scope && <p className="muted small">{SUBSTANTIVE_UNAVAILABLE}</p>}
            <div className="review-actions">
              <button className="primary" disabled={!r.content_available || !scopes[r.review_id]}
                onClick={() => decide(r, true)}>
                Approve &amp; send
              </button>
              <button className="secondary danger" onClick={() => decide(r, false)}>
                Reject
              </button>
              <button className="secondary" onClick={() => openConversation(() => {
                setSelectedThread(null); setSelectedConversation(r.review_id);
              })}>
                Open conversation
              </button>
            </div>
          </div>
        ))
      )}
    </section>
    {privateDrafts.length > 0 && <section className="console-step">
      <h2>Private drafts</h2>
      <p className="muted">Prepared under your prepare-only policy. These are never sent to the person who asked and cannot be approved.</p>
      {privateDrafts.map((d) => (
        <div key={d.review_id} className="review-card">
          <div className="review-draft">{d.draft_content}</div>
        </div>
      ))}
    </section>}
  </>;

  const conversationsPanel = <div className="conversations-layout">
    <section className="console-step conversations-list-panel">
      {humanConversations.length > 0 && <>
        <h2>Under your control</h2>
        <div className="conversation-list">
          {humanConversations.map((c, index) => <ConversationButton key={c.thread_id} item={c} index={index}
            selected={selectedThread === c.thread_id}
            onOpen={() => { setSelectedConversation(null); setSelectedThread(c.thread_id); }} />)}
        </div>
      </>}
      <h2>All conversations</h2>
      {conversations.length === 0
        ? <EmptyState icon={<MessagesSquare size={22} />} title="No conversations yet">
            Conversations start when someone contacts one of your published agents.
          </EmptyState>
        : <div className="conversation-list">
            {conversations.map((c, index) => <ConversationButton key={c.thread_id} item={c} index={index}
              selected={selectedThread === c.thread_id}
              onOpen={() => { setSelectedConversation(null); setSelectedThread(c.thread_id); }} />)}
          </div>}
    </section>
    <div className="conversation-detail">
      {selectedDetail ?? <EmptyState icon={<MessageSquareText size={22} />} title="Choose a conversation">
        Open a conversation to read it, take over from your agent, or hand it back.
      </EmptyState>}
    </div>
  </div>;

  return (
    <div className="console">
      <header className="console-header">
        <h1>Your practice</h1>
        <p className="muted">Create agents that act for you or your firm by talking them through your work,
          review what they prepare, and manage your team.</p>
      </header>
      <Tabs label="Your practice" selected={tab} onSelect={setTab} tabs={[
        { id: "inbox", label: "Inbox", icon: <Inbox size={16} aria-hidden="true" />,
          count: reviews.length, countLabel: `${reviews.length} awaiting review`, panel: inbox },
        { id: "agent", label: "Agents", icon: <Bot size={16} aria-hidden="true" />,
          panel: <ProfessionalBuilder show="agent" /> },
        { id: "conversations", label: "Conversations", icon: <MessagesSquare size={16} aria-hidden="true" />,
          count: conversationCount, countLabel: `${conversationCount} conversations`, panel: conversationsPanel },
        { id: "connections", label: "Connections", icon: <Handshake size={16} aria-hidden="true" />,
          panel: <ConnectionsPanel /> },
        { id: "team", label: "Team", icon: <Users size={16} aria-hidden="true" />,
          panel: <ProfessionalBuilder show="team" /> },
      ]} />
    </div>
  );
}
