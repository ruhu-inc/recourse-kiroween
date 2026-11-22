import { useEffect, useRef, useState } from "react";
import { MessageSquare } from "lucide-react";
import {
  api,
  type DirectChatField,
  type DirectChatGrant,
  type DirectChatMessageRequest,
  type DirectChatMessageResult,
  type DirectChatPreview,
  type DirectChatPreviewRequest,
  type FactView,
  type MatterDocument,
  type ThreadView,
  type TimelineTurn,
} from "../lib/api";
import { EmptyState } from "./EmptyState";
import { readyVersions } from "./lawyerWorkFiles";
import { useToast } from "./Toast";
import "../styles/ux-lawyer-work.css";

export interface DirectChatApi {
  timeline: (matterId: string) => Promise<{ turns: TimelineTurn[] }>;
  directChat: (grantId: string) => Promise<DirectChatGrant>;
  previewDirectChat: (body: DirectChatPreviewRequest) => Promise<DirectChatPreview>;
  openDirectChat: (previewId: string, expectedHash: string, maxMessages?: number) => Promise<DirectChatGrant>;
  revokeDirectChat: (grantId: string) => Promise<DirectChatGrant>;
  sendDirectMessage: (grantId: string, body: DirectChatMessageRequest) => Promise<DirectChatMessageResult>;
  thread: (threadId: string) => Promise<ThreadView>;
}

export interface DirectChatPanelProps {
  matterId: string;
  recipient: { agent_id: string; display_name: string };
  confirmedFacts: FactView[];
  documents: MatterDocument[];
  client?: DirectChatApi;
}

const MESSAGE_TYPES: Record<string, string> = {
  service_query: "Question about their services",
  capability_query: "Whether they can help",
  clarification_request: "Clarification",
};
const FIELD_LABELS: Record<DirectChatField, string> = {
  free_text: "What you write",
  facts: "Facts you confirmed",
  files: "Files",
  excerpts: "Excerpts",
};

const statusOf = (e: unknown) =>
  typeof e === "object" && e && "status" in e && typeof (e as { status: unknown }).status === "number"
    ? (e as { status: number }).status : null;
const messageOf = (e: unknown) => String(e instanceof Error ? e.message : e).replace(/^Error: /, "");
const when = (iso: string | null | undefined) => iso
  ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
  : "";

// A direct chat with one professional agent on this matter, inside a grant the
// client reviewed and confirmed: its purpose, what may be shared, how many
// messages, and until when. Nothing outside the grant can be sent.
export function DirectChatPanel({ matterId, recipient, confirmedFacts, documents, client = api }: DirectChatPanelProps) {
  const notify = useToast();
  const live = useRef(true);
  const [loading, setLoading] = useState(true);
  const [grant, setGrant] = useState<DirectChatGrant | null>(null);
  const [ended, setEnded] = useState<DirectChatGrant[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  // Setup
  const [purpose, setPurpose] = useState("");
  const [shareFacts, setShareFacts] = useState(false);
  const [factKeys, setFactKeys] = useState<string[]>([]);
  const [shareFiles, setShareFiles] = useState(false);
  const [fileIds, setFileIds] = useState<string[]>([]);
  const [maxMessages, setMaxMessages] = useState(20);
  const [preview, setPreview] = useState<DirectChatPreview | null>(null);

  // Active chat
  const [thread, setThread] = useState<ThreadView | null>(null);
  const [text, setText] = useState("");
  const [messageType, setMessageType] = useState("service_query");
  const [disclosed, setDisclosed] = useState<string[]>([]);
  const [lastResult, setLastResult] = useState<DirectChatMessageResult | null>(null);
  const [confirmEnd, setConfirmEnd] = useState(false);
  // The id of a send whose outcome is unknown, reused so a retry is not sent twice.
  const pendingSend = useRef<{ id: string; text: string } | null>(null);

  const files = readyVersions(documents);

  async function loadThread(g: DirectChatGrant) {
    try {
      const view = await client.thread(g.thread_id);
      if (live.current) setThread(view);
    } catch {
      if (live.current) setThread(null);
    }
  }

  async function load() {
    setLoading(true); setError("");
    try {
      const { turns } = await client.timeline(matterId);
      const ids = turns
        .filter((t) => t.kind === "direct_chat_granted" && t.data?.recipient_agent_id === recipient.agent_id)
        .map((t) => String(t.data.grant_id))
        .filter(Boolean);
      const grants = await Promise.all(Array.from(new Set(ids)).map((id) => client.directChat(id).catch(() => null)));
      const known = grants.filter((g): g is DirectChatGrant => g !== null);
      const active = [...known].reverse().find((g) => g.state === "active") ?? null;
      if (!live.current) return;
      setGrant(active);
      setEnded(known.filter((g) => g.state !== "active"));
      if (active) await loadThread(active);
    } catch (e) {
      if (live.current) setError(`Direct chats could not be loaded: ${messageOf(e)}`);
    } finally {
      if (live.current) setLoading(false);
    }
  }

  useEffect(() => {
    live.current = true;
    void load();
    return () => { live.current = false; };
  }, [matterId, recipient.agent_id]);

  const toggle = (list: string[], value: string, set: (v: string[]) => void) =>
    set(list.includes(value) ? list.filter((x) => x !== value) : [...list, value]);

  async function review() {
    if (!purpose.trim() || busy) return;
    setBusy(true); setError("");
    const fields: DirectChatField[] = ["free_text"];
    if (shareFacts && factKeys.length) fields.push("facts");
    if (shareFiles && fileIds.length) fields.push("files");
    try {
      const pv = await client.previewDirectChat({
        matter_id: matterId,
        recipient_agent_id: recipient.agent_id,
        purpose: purpose.trim(),
        permitted_fields: fields,
        permitted_fact_keys: fields.includes("facts") ? factKeys : [],
        selected_file_ids: fields.includes("files") ? fileIds : [],
      });
      if (live.current) setPreview(pv);
    } catch (e) {
      if (!live.current) return;
      setError(statusOf(e) === 409
        ? `Nothing was opened. ${messageOf(e)}`
        : messageOf(e));
    } finally {
      if (live.current) setBusy(false);
    }
  }

  async function open() {
    if (!preview || busy) return;
    setBusy(true); setError("");
    try {
      const g = await client.openDirectChat(preview.preview_id, preview.preview_hash, maxMessages);
      if (!live.current) return;
      setGrant(g); setPreview(null); setPurpose(""); setFactKeys([]); setFileIds([]);
      setShareFacts(false); setShareFiles(false);
      notify({ tone: "success", message: `Direct chat with ${recipient.display_name} opened.` });
      await loadThread(g);
    } catch (e) {
      if (!live.current) return;
      if (statusOf(e) === 409) {
        setPreview(null);
        setError("Nothing was opened. The details changed or the preview expired after you reviewed it. Review it again.");
      } else {
        setError(messageOf(e));
      }
    } finally {
      if (live.current) setBusy(false);
    }
  }

  async function send() {
    if (!grant || busy) return;
    const body = text.trim();
    if (!body) return;
    setBusy(true); setError(""); setLastResult(null);
    if (!pendingSend.current || pendingSend.current.text !== body) {
      pendingSend.current = { id: crypto.randomUUID(), text: body };
    }
    try {
      const result = await client.sendDirectMessage(grant.grant_id, {
        client_message_id: pendingSend.current.id,
        message_type: messageType,
        text: body,
        disclosed_fact_keys: disclosed,
      });
      if (!live.current) return;
      pendingSend.current = null;
      setLastResult(result); setText(""); setDisclosed([]);
      if (result.state !== "held") notify({ tone: "success", message: `Sent to ${recipient.display_name}.` });
      const fresh = await client.directChat(grant.grant_id).catch(() => null);
      if (live.current && fresh) setGrant(fresh);
      await loadThread(grant);
    } catch (e) {
      if (!live.current) return;
      const status = statusOf(e);
      // A refusal is final; only an unknown outcome keeps the id for a retry.
      if (status !== null) pendingSend.current = null;
      setError(status === 403 ? `Not sent. ${messageOf(e)}`
        : status === null ? `${messageOf(e)} It may not have been sent. Send again to retry; it will not be sent twice.`
        : messageOf(e));
    } finally {
      if (live.current) setBusy(false);
    }
  }

  async function end() {
    if (!grant || busy) return;
    setBusy(true); setError("");
    try {
      const g = await client.revokeDirectChat(grant.grant_id);
      if (!live.current) return;
      setGrant(null); setThread(null); setConfirmEnd(false);
      setEnded((list) => [g, ...list.filter((x) => x.grant_id !== g.grant_id)]);
      notify({ tone: "info", message: `Direct chat with ${recipient.display_name} ended. Nothing more can be sent in it.` });
    } catch (e) {
      if (live.current) setError(messageOf(e));
    } finally {
      if (live.current) setBusy(false);
    }
  }

  const factValue = (key: string) => confirmedFacts.find((f) => f.key === key)?.value ?? "";

  if (loading) return <p className="muted small" role="status">Loading direct chat…</p>;

  return (
    <section className="dc-panel" aria-label={`Direct chat with ${recipient.display_name}`}>
      {error && <p className="error" role="alert">{error}</p>}

      {grant ? <>
        <header className="dc-head">
          <h3>Direct chat with {recipient.display_name}</h3>
          <p className="muted small">
            {grant.messages_used} of {grant.max_messages} messages used · open until {when(grant.expires_at)}
          </p>
          <p className="muted small">Purpose: {grant.purpose}</p>
          <p className="muted small">May include: {grant.permitted_fields.map((f) => FIELD_LABELS[f] ?? f).join(", ")}</p>
        </header>

        {thread && thread.messages.length > 0 ? (
          <ul className="dc-thread" aria-label="Messages in this chat">
            {thread.messages.map((m) => {
              const theirs = m.sender_agent_id === recipient.agent_id;
              const kind = MESSAGE_TYPES[m.message_type]?.toLowerCase() ?? m.message_type.replaceAll("_", " ");
              return (
                <li key={m.id} className={theirs ? "dc-msg dc-msg-theirs" : "dc-msg dc-msg-mine"}>
                  <span className="dc-msg-who">{theirs ? recipient.display_name : "You"}</span>
                  <span>{theirs ? `replied (${kind})` : `sent: ${kind}`}</span>
                  {m.provenance && <span className="badge neutral">{m.provenance.replaceAll("_", " ")}</span>}
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="muted small">No messages yet. Replies also appear in this matter's conversation.</p>
        )}

        {lastResult?.state === "held" && <p className="dc-held" role="status">
          Held privately until the conflict check clears — not sent.
        </p>}

        <form className="dc-composer" onSubmit={(e) => { e.preventDefault(); void send(); }}>
          <label className="field-label">Message
            <textarea value={text} maxLength={8000} rows={3} disabled={busy || grant.messages_used >= grant.max_messages}
              onChange={(e) => setText(e.target.value)} placeholder={`Write to ${recipient.display_name}…`} />
          </label>
          <label className="field-label">Kind of message
            <select value={messageType} onChange={(e) => setMessageType(e.target.value)} disabled={busy}>
              {Object.entries(MESSAGE_TYPES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          {grant.permitted_fact_keys.length > 0 && <fieldset disabled={busy}>
            <legend>Include confirmed facts</legend>
            {grant.permitted_fact_keys.map((key) => <label key={key} className="team-permission">
              <input type="checkbox" checked={disclosed.includes(key)}
                onChange={() => toggle(disclosed, key, setDisclosed)} />
              {key.replaceAll("_", " ")}{factValue(key) && <span className="muted small"> · {factValue(key)}</span>}
            </label>)}
          </fieldset>}
          {grant.messages_used >= grant.max_messages && <p className="muted small">
            This chat has used all its messages. End it and open a new one to continue.
          </p>}
          <div className="builder-actions">
            <button className="primary" disabled={busy || !text.trim() || grant.messages_used >= grant.max_messages}>
              {busy ? "Sending…" : "Send"}</button>
            {!confirmEnd
              ? <button type="button" className="secondary danger" disabled={busy} onClick={() => setConfirmEnd(true)}>End this chat</button>
              : <span className="dc-confirm" role="group" aria-label="Confirm ending the chat">
                  <span className="small">End it? Nothing more can be sent in this chat.</span>
                  <button type="button" className="secondary danger" disabled={busy} onClick={() => void end()}>Yes, end chat</button>
                  <button type="button" className="link-btn" disabled={busy} onClick={() => setConfirmEnd(false)}>Keep it open</button>
                </span>}
          </div>
        </form>
      </> : preview ? (
        <div className="builder-proposal" role="region" aria-label="Review the direct chat">
          <h3>This chat would allow</h3>
          <dl className="dc-grant">
            <div><dt>With</dt><dd>{recipient.display_name}</dd></div>
            <div><dt>Purpose</dt><dd>{preview.purpose}</dd></div>
            <div><dt>May include</dt><dd>{preview.permitted_fields.map((f) => FIELD_LABELS[f] ?? f).join(", ")}</dd></div>
            {preview.permitted_fact_keys.length > 0 && <div><dt>Facts</dt><dd>
              <ul>{preview.permitted_fact_keys.map((key) => <li key={key}>{key.replaceAll("_", " ")}: {factValue(key)}</li>)}</ul>
            </dd></div>}
            {preview.selected_file_ids.length > 0 && <div><dt>Files</dt><dd>{preview.selected_file_ids.length}</dd></div>}
            {preview.jurisdiction && <div><dt>Jurisdiction</dt><dd>{preview.jurisdiction}</dd></div>}
            <div><dt>Open until</dt><dd>{when(preview.expires_at)}</dd></div>
            <div><dt>Messages</dt><dd>Up to {maxMessages}</dd></div>
          </dl>
          <p className="muted small">You can end the chat at any time. Anything not listed here cannot be sent in it.</p>
          <div className="builder-actions">
            <button className="primary" disabled={busy} onClick={() => void open()}>Open direct chat</button>
            <button className="secondary" disabled={busy} onClick={() => setPreview(null)}>Change</button>
          </div>
        </div>
      ) : (
        <form className="dc-setup" onSubmit={(e) => { e.preventDefault(); void review(); }}>
          <EmptyState icon={<MessageSquare size={22} />} title={`No open chat with ${recipient.display_name}`}>
            Write to their agent directly. You decide what the chat may carry before it opens.
          </EmptyState>
          <label className="field-label">What is this chat for?
            <textarea value={purpose} required maxLength={2000} rows={2} disabled={busy}
              placeholder="e.g. Ask whether they can review my tenancy agreement"
              onChange={(e) => setPurpose(e.target.value)} />
          </label>
          <fieldset disabled={busy}>
            <legend>Besides what you write, it may include</legend>
            <label className="team-permission">
              <input type="checkbox" checked={shareFacts} disabled={confirmedFacts.length === 0}
                onChange={(e) => setShareFacts(e.target.checked)} />Facts you confirmed
            </label>
            {shareFacts && <div className="dc-choices">
              {confirmedFacts.map((f) => <label key={f.id} className="team-permission">
                <input type="checkbox" checked={factKeys.includes(f.key)} onChange={() => toggle(factKeys, f.key, setFactKeys)} />
                {f.key.replaceAll("_", " ")} <span className="muted small">· {f.value}</span>
              </label>)}
            </div>}
            <label className="team-permission">
              <input type="checkbox" checked={shareFiles} disabled={files.length === 0}
                onChange={(e) => setShareFiles(e.target.checked)} />Files
            </label>
            {shareFiles && <div className="dc-choices">
              {files.map((f) => <label key={f.versionId} className="team-permission">
                <input type="checkbox" checked={fileIds.includes(f.versionId)} onChange={() => toggle(fileIds, f.versionId, setFileIds)} />
                Document {f.index + 1}
              </label>)}
            </div>}
          </fieldset>
          <label className="field-label">Most messages in this chat
            <input type="number" min={1} max={200} value={maxMessages} disabled={busy}
              onChange={(e) => setMaxMessages(Math.min(200, Math.max(1, Number(e.target.value) || 1)))} />
          </label>
          <button className="primary" disabled={busy || !purpose.trim()}>Review what this chat allows</button>
        </form>
      )}

      {ended.length > 0 && <details className="dc-ended">
        <summary className="small">Earlier chats with {recipient.display_name} ({ended.length})</summary>
        <ul>{ended.map((g) => <li key={g.grant_id} className="small">
          {g.purpose} · <span className="badge neutral">{g.state}</span> · {g.messages_used} messages
        </li>)}</ul>
      </details>}
    </section>
  );
}
