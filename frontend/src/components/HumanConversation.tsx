import { friendlyError } from "../lib/errors";
import { useEffect, useRef, useState } from "react";
import { FileText } from "lucide-react";
import { MessageContent } from "./MessageContent";
import { Avatar } from "./Avatar";
import { Skeleton } from "./Skeleton";
import { SharedDocReader } from "./SharedDocReader";
import { titleCase } from "../lib/titleCase";
import {
  api, ApiError, REPLY_SCOPES, SUBSTANTIVE_UNAVAILABLE,
  type HumanConversation as Conversation, type HumanControlRequest,
} from "../lib/api";

export function HumanConversation({ reviewId, threadId, onChanged, editDraft = false }: {
  reviewId?: string; threadId?: string; onChanged: () => Promise<void>;
  // Opened from a review's Edit: taking over starts the reply from the draft.
  editDraft?: boolean;
}) {
  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [reply, setReply] = useState("");
  const [replyScope, setReplyScope] = useState("");
  const [summary, setSummary] = useState("");
  const [approved, setApproved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<HumanControlRequest | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showSharedDocs, setShowSharedDocs] = useState(false);
  // The prepared draft the reply box last started from, so it is offered once.
  const [startedFrom, setStartedFrom] = useState<string | null>(null);
  const startedRef = useRef<string | null>(null);
  const currentRequest = useRef<HumanControlRequest | null>(null);
  const inFlight = useRef(false);
  const mounted = useRef(true);

  async function read(before?: string) {
    if (reviewId) return api.humanConversation(reviewId, before);
    if (threadId) return api.professionalConversation(threadId, before);
    throw new Error("A conversation is required.");
  }

  async function refresh() {
    const context = await read();
    if (mounted.current) {
      setConversation(context);
      setApproved(false);
      // Once you control the conversation, your reply starts from the agent's
      // prepared draft. You edit it and send it as your own reply.
      const draft = context.prepared_draft ?? null;
      if (draft && context.mode === "human" && context.controlled_by_you) {
        if (startedRef.current !== draft) {
          startedRef.current = draft;
          setStartedFrom(draft);
          setReply((current) => (current.trim() ? current : draft));
        }
      }
    }
  }

  useEffect(() => {
    mounted.current = true;
    refresh().catch((e) => { if (mounted.current) setError(friendlyError(e)); });
    return () => { mounted.current = false; };
  }, [reviewId, threadId]);

  async function olderMessages() {
    if (!conversation?.before_message_id || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    try {
      const older = await read(conversation.before_message_id);
      if (!mounted.current) return;
      if (older.exchange_hash !== conversation.exchange_hash || older.revision !== conversation.revision) {
        await refresh();
        setError("The conversation changed. Review the latest messages before deciding.");
      } else {
        setConversation({ ...conversation, before_message_id: older.before_message_id,
          messages: [...older.messages, ...conversation.messages] });
      }
    } catch (e) {
      if (mounted.current) setError(friendlyError(e));
    } finally {
      inFlight.current = false;
      if (mounted.current) setBusy(false);
    }
  }

  async function act(action: HumanControlRequest["action"]) {
    if (!conversation || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    const request = currentRequest.current ?? {
      operation_id: crypto.randomUUID(), action,
      expected_revision: conversation.revision, exchange_hash: conversation.exchange_hash,
      originating_message_id: conversation.originating_message_id,
      text: action === "human_reply" ? reply : action === "resume" ? summary : "",
      ...(action === "human_reply" ? { reply_scope: replyScope } : {}),
    };
    currentRequest.current = request;
    setPending(request);
    try {
      if (reviewId) await api.controlConversation(reviewId, request);
      else if (threadId) await api.controlProfessionalConversation(threadId, request);
      else throw new Error("A conversation is required.");
      currentRequest.current = null;
      if (!mounted.current) return;
      setPending(null);
      if (request.action === "human_reply") { setReply(""); setReplyScope(""); }
      if (request.action === "resume") setSummary("");
      await refresh();
      await onChanged();
    } catch (e) {
      if (!mounted.current) return;
      if (e instanceof ApiError && [400, 403, 404, 409, 422].includes(e.status)) {
        currentRequest.current = null;
        setPending(null);
        await refresh().catch(() => {});
      }
      setError(friendlyError(e));
    } finally {
      inFlight.current = false;
      if (mounted.current) setBusy(false);
    }
  }

  if (!conversation) return error
    ? <p className="error" role="alert">{error}</p>
    : <section className="console-step"><Skeleton label="Loading conversation" variant="messages" count={3} /></section>;
  const locked = busy || pending !== null;
  const controlling = conversation.mode === "human" && conversation.controlled_by_you;
  const sharedDocuments = conversation.shared_documents ?? [];
  const firstShared = sharedDocuments[0];
  return <section className="console-step" aria-label="Professional conversation">
    <h2>Conversation</h2>
    {conversation.subject && <p className="muted">{conversation.subject}</p>}
    <p role="status">{conversation.mode === "human"
      ? `Human control · ${conversation.controller_display_name ?? "professional"}`
      : "Agent operation"}</p>
    {error && <p className="error" role="alert">{error}</p>}
    {!conversation.can_reply && <p className="muted">
      The person's permission is paused, stopped or needs renewing. Messages and replies are held.
    </p>}
    {conversation.before_message_id && <button className="link-btn" disabled={locked}
      onClick={olderMessages}>Earlier messages</button>}
    <div aria-label="Conversation messages">
      {conversation.messages.map((m) => <div className="review-card" key={m.id}>
        <div className="review-card-head">
          {m.role === "client"
            ? <Avatar kind="person" name="Enquirer" seed={`client:${conversation.thread_id}`} size="sm" />
            : m.provenance === "human_authored"
              ? <Avatar kind="person" name={m.author_display_name ?? "Professional"} size="sm" />
              : <Avatar kind="agent" name="AI assistant" seed={`agent:${conversation.thread_id}`} size="sm" />}
          <strong>{m.role === "client" ? "Enquirer" : m.provenance === "human_authored"
            ? m.author_display_name ?? "Professional" : "AI assistant"}</strong>
        </div>
        <div className="review-draft">
          {m.role === "client" || m.provenance === "human_authored"
            ? <div className="plain-message">{m.text}</div>
            : <MessageContent text={m.text} />}
        </div>
      </div>)}
    </div>
    {pending && <button className="primary" disabled={busy}
      onClick={() => act(pending.action)}>Retry pending action</button>}
    {conversation.mode === "agent" && <>
      {editDraft && conversation.prepared_draft && <p className="muted small">
        Take over to edit the agent's draft. Your reply starts from it and is sent only when you send it.
      </p>}
      <button className="primary" disabled={locked}
        onClick={() => act("takeover")}>{editDraft ? "Take over and edit" : "Take over conversation"}</button>
    </>}
    {controlling && <>
      <label className="field-label" htmlFor="human-response">Your reply</label>
      {startedFrom && reply === startedFrom && <p className="muted small" role="status">
        Started from your agent's prepared draft. Edit it before you send it.
      </p>}
      <textarea id="human-response" value={reply} maxLength={12000} rows={5} disabled={locked}
        onChange={(e) => setReply(e.target.value)} />
      <label className="field-label" htmlFor="reply-scope">This reply is</label>
      <select id="reply-scope" value={replyScope} disabled={locked}
        onChange={(e) => setReplyScope(e.target.value)}>
        <option value="">Choose a scope…</option>
        {conversation.approved_reply_scope && <option value={conversation.approved_reply_scope}>{conversation.approved_reply_scope.replaceAll("_", " ")}</option>}
              {REPLY_SCOPES.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
      </select>
      {!conversation.approved_reply_scope && <p className="muted small">{SUBSTANTIVE_UNAVAILABLE}</p>}
      <button className="primary"
        disabled={locked || !conversation.can_reply || !reply.trim() || !replyScope}
        onClick={() => act("human_reply")}>Send human reply</button>
      <label className="field-label" htmlFor="handoff-summary">Summary for the assistant</label>
      <textarea id="handoff-summary" value={summary} maxLength={12000} rows={4} disabled={locked}
        onChange={(e) => { setSummary(e.target.value); setApproved(false); }} />
      <label><input type="checkbox" checked={approved} disabled={locked}
        onChange={(e) => setApproved(e.target.checked)} /> I approve this summary of the human exchange.</label>
      <p className="muted small">Returning control does not resend held responses or widen the person's permissions.</p>
      <button className="secondary"
        disabled={locked || !conversation.can_reply || !summary.trim() || !approved}
        onClick={() => act("resume")}>Return to assistant</button>
    </>}
    {firstShared && conversation.recipient_agent_id && <div className="ux-detail-shared-docs">
      <button type="button" className="secondary" aria-expanded={showSharedDocs}
        data-testid="toggle-conversation-shared-docs"
        onClick={() => setShowSharedDocs((open) => !open)}>
        <FileText size={14} aria-hidden="true" />{" "}
        {titleCase(showSharedDocs ? "Hide shared document" : "Inspect shared client document")}
      </button>
      {showSharedDocs && <SharedDocReader
        key={`${firstShared.package_hash}:${firstShared.package_revision}`}
        recipientAgentId={conversation.recipient_agent_id}
        initialMatterId={firstShared.matter_id}
        initialPurpose={firstShared.purpose}
        initialPackageHash={firstShared.package_hash}
        initialPackageRevision={firstShared.package_revision}
        initialVersionId={firstShared.file_ids[0] ?? ""}
        initialAnchorId={firstShared.file_ids.length ? "" : firstShared.excerpt_ids[0] ?? ""} />}
    </div>}
    <button className="link-btn" disabled={locked}
      onClick={() => refresh().catch((e) => setError(friendlyError(e)))}>Refresh conversation</button>
  </section>;
}
