import { useEffect, useState } from "react";
import { ProfessionalBuilder } from "./ProfessionalBuilder";
import { HumanConversation } from "./HumanConversation";
import { ConnectionsPanel } from "./ConnectionsPanel";
import {
  api,
  REPLY_SCOPES,
  SUBSTANTIVE_UNAVAILABLE,
  type PrivateDraftItem,
  type ReviewItem,
} from "../lib/api";

// The professional side: create a profile, verify, configure and publish an
// agent, and work a review inbox. Everything drives the real endpoints — a
// published config is what the firm agent reasons over (no canned behaviour).
export function ProfessionalConsole() {
  const [reviews, setReviews] = useState<ReviewItem[]>([]);
  const [privateDrafts, setPrivateDrafts] = useState<PrivateDraftItem[]>([]);
  const [humanConversations, setHumanConversations] = useState<Array<{ review_id: string | null; thread_id: string }>>([]);
  const [selectedConversation, setSelectedConversation] = useState<string | null>(null);
  const [conversations, setConversations] = useState<Array<{ thread_id: string }>>([]);
  const [selectedThread, setSelectedThread] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [scopes, setScopes] = useState<Record<string, string>>({});

  async function refreshInbox() {
    try {
      const [r, held, threads] = await Promise.all([
        api.reviewInbox(), api.humanConversations(), api.professionalConversations(),
      ]);
      setReviews(r.reviews);
      setPrivateDrafts(r.private_drafts ?? []);
      setHumanConversations(held.conversations);
      setConversations(threads.conversations);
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
      } else {
        await api.rejectReview(review.review_id);
      }
      await refreshInbox();
    } catch (e) {
      setError(String(e));
    }
  }

  return (
    <div className="console">
      <h1>Professional console</h1>
      {error && <p className="error" role="alert">{error}</p>}

      <ProfessionalBuilder />

      <section className="console-step">
        <h2>Review inbox</h2>
        {reviews.length === 0 ? (
          <p className="muted">No responses awaiting your review.</p>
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
                {REPLY_SCOPES.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
              </select>
              <p className="muted small">{SUBSTANTIVE_UNAVAILABLE}</p>
              <div className="review-actions">
                <button className="primary" disabled={!r.content_available || !scopes[r.review_id]}
                  onClick={() => decide(r, true)}>
                  Approve &amp; send
                </button>
                <button className="secondary" onClick={() => decide(r, false)}>
                  Reject
                </button>
                <button className="secondary" onClick={() => {
                  setSelectedThread(null); setSelectedConversation(r.review_id);
                }}>
                  Open conversation
                </button>
              </div>
            </div>
          ))
        )}
        <button className="link-btn" onClick={refreshInbox}>
          Refresh
        </button>
      </section>
      {privateDrafts.length > 0 && <section className="console-step">
        <h2>Private drafts</h2>
        <p className="muted">Prepared under your prepare-only policy. These are never sent to the client and cannot be approved.</p>
        {privateDrafts.map((d) => (
          <div key={d.review_id} className="review-card">
            <div className="review-draft">{d.draft_content}</div>
          </div>
        ))}
      </section>}
      {humanConversations.length > 0 && <section className="console-step">
        <h2>Conversations under your control</h2>
        {humanConversations.map((c, index) => <button className="secondary" key={c.thread_id}
          onClick={() => {
            setSelectedConversation(null); setSelectedThread(c.thread_id);
          }}>Conversation {index + 1}</button>)}
      </section>}
      {conversations.length > 0 && <section className="console-step">
        <h2>Conversations</h2>
        {conversations.map((c, index) => <button className="secondary" key={c.thread_id}
          onClick={() => {
            setSelectedConversation(null); setSelectedThread(c.thread_id);
          }}>Open conversation {index + 1}</button>)}
      </section>}
      <ConnectionsPanel />
      {selectedThread ? <HumanConversation key={selectedThread}
        threadId={selectedThread} onChanged={refreshInbox} />
        : selectedConversation && <HumanConversation key={selectedConversation}
          reviewId={selectedConversation} onChanged={refreshInbox} />}
    </div>
  );
}
