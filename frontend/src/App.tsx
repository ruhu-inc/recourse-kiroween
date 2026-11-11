import { useEffect, useRef, useState } from "react";
import { AgentPresence, type Presence } from "./components/AgentPresence";
import { DisclosurePreview } from "./components/DisclosurePreview";
import { FactsPanel } from "./components/FactsPanel";
import { JurisdictionConfirmation } from "./components/JurisdictionConfirmation";
import { MatterTimeline, type TimelineItem } from "./components/MatterTimeline";
import { ProfessionalConsole } from "./components/ProfessionalConsole";
import { useConversationWork } from "./lib/useConversationWork";
import {
  isPreviewChanged,
  keptSelection,
  sendConfirmed,
  sentCount,
  type SendAttempt,
} from "./lib/contactSend";
import {
  ApiError,
  api,
  type Coverage,
  type FactView,
  type InquirySummary,
  type MandatePreview,
  type MatterItem,
  type MyAgent,
  type RegistryAgent,
  type TimelineTurn,
  waitForJob,
} from "./lib/api";

const DEFAULT_GOAL =
  "Ask whether they handle this and what a consultation involves";

function str(v: unknown, fallback = ""): string {
  return typeof v === "string" ? v : fallback;
}

// Map one persisted turn to what the timeline renders. Network events carry
// server-resolved names, owner, provenance and the real reply text, so a reload
// shows exactly what happened with correct attribution.
function turnToItem(t: TimelineTurn): TimelineItem {
  if (t.role === "user") return { kind: "user", text: t.text };
  if (t.role === "agent") return { kind: "agent", text: t.text };
  if (t.role === "system") return { kind: "system", text: t.text };
  const d = t.data;
  const name = str(d.recipient_display_name, "A professional agent");
  const owner = str(d.responding_owner_display_name, "its owner");
  switch (t.kind) {
    case "mandate_granted": {
      const keys = Array.isArray(d.shareable_fact_keys)
        ? (d.shareable_fact_keys as string[])
        : [];
      return {
        kind: "review",
        reviewer: "You",
        text:
          `Mandate approved: ask “${str(d.question)}”, sharing ` +
          (keys.length ? keys.join(", ") : "no facts") +
          ". No payment authority.",
      };
    }
    case "request_sent":
      return { kind: "system", text: `Request sent to ${name}.` };
    case "reply":
      return {
        kind: "peer",
        sender: name,
        ownerDisplayName: owner,
        agentType: str(d.recipient_agent_type) || null,
        provenance: str(d.provenance) || null,
        authorDisplayName: str(d.human_author_display_name) || null,
        replyScope: str(d.reply_scope) || null,
        text: str(d.reply_text, "(reply unavailable)"),
      };
    case "waiting":
      return {
        kind: "system",
        text: str(d.outcome) === "held_for_human"
          ? `Your message to ${name} is waiting for the professional who has taken over this conversation.`
          : `${name} (AI agent for ${owner}) prepared an answer that is waiting for a lawyer to review before it is sent to you.`,
      };
    case "prepared_private":
      return {
        kind: "system",
        text: `${name} (AI agent for ${owner}) received your request. Its policy doesn't allow an automatic reply, so no reply is pending from this agent.`,
      };
    case "declined":
      return {
        kind: "system",
        text: `${name} declined to answer automatically.`,
      };
    case "human_control":
      return { kind: "system", text: str(d.outcome) === "resume"
        ? `${str(d.human_author_display_name, "A professional")} returned this conversation to the assistant with an approved handoff summary.`
        : `${str(d.human_author_display_name, "A professional")} took over this conversation. Automated replies are held.` };
    default:
      return { kind: "system", text: `${name}: ${t.kind ?? "update"}.` };
  }
}

export function App() {
  const [agent, setAgent] = useState<MyAgent | null>(null);
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [matters, setMatters] = useState<MatterItem[] | null>(null);
  const [summary, setSummary] = useState<InquirySummary | null>(null);
  // The persisted timeline (server truth) plus transient local notes (hints
  // that are not conversation turns, cleared when switching matters).
  const [serverItems, setServerItems] = useState<TimelineItem[]>([]);
  const [localNotes, setLocalNotes] = useState<TimelineItem[]>([]);
  const [presence, setPresence] = useState<Presence>("idle");
  const [input, setInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [factNotice, setFactNotice] = useState<string | null>(null);
  // Narrow screens only: whether the facts sheet is open over the conversation.
  const [factsOpen, setFactsOpen] = useState(false);
  const [mode, setMode] = useState<"user" | "professional">("user");
  // Contact flow state: the user picks recipients from the real registry, then
  // reviews an exact disclosure preview before anything is granted or sent.
  const [registry, setRegistry] = useState<RegistryAgent[] | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [preview, setPreview] = useState<MandatePreview | null>(null);
  const [sharedKeys, setSharedKeys] = useState<Set<string>>(new Set());
  const [goalInput, setGoalInput] = useState(DEFAULT_GOAL);
  const [questionInput, setQuestionInput] = useState("");
  // Progress of the confirmation in flight, so confirming again after a failure
  // finishes the same send instead of starting a second one.
  const sendAttempt = useRef<SendAttempt | null>(null);
  const selectedMatter = useRef<string | null>(null);
  selectedMatter.current = mode === "user" ? summary?.inquiry.id ?? null : null;
  const conversation = useConversationWork(selectedMatter.current,
    async (id) => refreshMatter(id, true));

  // On load: the persistent agent, coverage, and the user's existing matters so
  // they can resume where they left off (nothing lives only in React state).
  useEffect(() => {
    api.myAgent().then(setAgent).catch((e) => setError(String(e)));
    api.coverage().then(setCoverage).catch(() => undefined);
    api
      .listMatters()
      .then((r) => setMatters(r.matters))
      .catch((e) => setError(String(e)));
  }, []);

  function note(item: TimelineItem) {
    setLocalNotes((n) => [...n, item]);
  }

  async function refreshMatter(id: string, onlyIfSelected = false) {
    const [s, t] = await Promise.all([api.summary(id), api.timeline(id)]);
    if (onlyIfSelected && selectedMatter.current !== id) return;
    setSummary(s);
    setServerItems(t.turns.map(turnToItem));
  }

  function resetContactFlow() {
    sendAttempt.current = null;
    setRegistry(null);
    setSelected(new Set());
    setPreview(null);
    setSharedKeys(new Set());
    setGoalInput(DEFAULT_GOAL);
    setQuestionInput("");
  }

  async function openMatter(id: string) {
    setError(null);
    setFactNotice(null);
    setFactsOpen(false);
    setPresence("thinking");
    try {
      resetContactFlow();
      setLocalNotes([]);
      await refreshMatter(id);
    } catch (e) {
      setError(String(e));
    } finally {
      setPresence("idle");
    }
  }

  async function backToMatters() {
    setFactsOpen(false);
    setSummary(null);
    setServerItems([]);
    setLocalNotes([]);
    resetContactFlow();
    setFactNotice(null);
    try {
      setMatters((await api.listMatters()).matters);
    } catch (e) {
      setError(String(e));
    }
  }

  async function startMatter() {
    setFactsOpen(false);
    setError(null);
    setPresence("thinking");
    try {
      const inq = await api.createInquiry({
        conversation_language: "en",
      });
      resetContactFlow();
      await refreshMatter(inq.id);
      setLocalNotes([
        {
          kind: "agent",
          text:
            coverage && coverage.jurisdictions.length === 0
              ? "I can help you organise the facts and prepare for a professional. Legal answers aren't available yet — no reviewed jurisdiction is activated. Tell me what happened."
              : "Tell me what happened, and I'll research it and prepare your questions.",
        },
      ]);
    } catch (e) {
      setError(String(e));
    } finally {
      setPresence("idle");
    }
  }

  async function send() {
    if (!input.trim() || !summary || conversation.pending || presence === "working") return;
    const id = summary.inquiry.id;
    const text = input.trim();
    setInput("");
    setPresence("working");
    setError(null);
    try {
      await conversation.submit(text);
      await refreshMatter(id, true);
      if (selectedMatter.current === id) setLocalNotes([{
        kind: "system",
        text: "Your message is saved. The response is preparation help, not legal authority. " +
          "Review any suggested facts before they are shared.",
      }]);
    } catch (e) {
      if (selectedMatter.current === id) { setInput(text); setError(String(e)); }
    } finally {
      if (selectedMatter.current === id) setPresence("idle");
    }
  }

  // --- Fact confirm / reject / correct --------------------------------------
  async function confirmFact(f: FactView) {
    if (!summary) return;
    const id = summary.inquiry.id;
    try {
      await api.confirmFact(f.id);
      if (selectedMatter.current === id) {
        setFactNotice(null);
        resetContactFlow();
        await refreshMatter(id, true);
      }
    } catch (e) {
      if (selectedMatter.current === id) setError(String(e));
    }
  }

  async function rejectFact(f: FactView) {
    if (!summary) return;
    const id = summary.inquiry.id;
    try {
      await api.rejectFact(f.id);
      if (selectedMatter.current === id) {
        setFactNotice(null);
        await refreshMatter(id, true);
      }
    } catch (e) {
      if (selectedMatter.current === id) setError(String(e));
    }
  }

  async function correctFact(f: FactView, newValue: string) {
    if (!summary) return;
    const id = summary.inquiry.id;
    try {
      await api.correctFact(f.id, newValue, f.version);
      // The server invalidated everything that depended on the old value.
      setFactNotice(
        "Corrected. Any pending preview, unused permission or unsent draft that " +
        "included the old value now needs fresh approval."
      );
      resetContactFlow();
      await refreshMatter(id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 412) {
        // The fact changed since this screen loaded: show the latest, do not
        // overwrite blindly.
        await refreshMatter(id);
        setFactNotice(
          `“${f.key}” changed elsewhere since you opened it. The latest value is now shown — re-apply your correction if it is still needed.`
        );
        throw e;
      }
      setError(String(e));
      throw e;
    }
  }

  // Step 2: discover real published professionals and let the user choose.
  async function openRecipientPicker() {
    if (!summary || !agent) return;
    setError(null);
    setPresence("thinking");
    try {
      const { agents } = await api.agentRegistry();
      setRegistry(agents);
      if (agents.length === 0) {
        note({
          kind: "system",
          text:
            "No professional agents are published yet. A lawyer can publish one in " +
            "the professional console (For lawyers).",
        });
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setPresence("idle");
    }
  }

  function toggleRecipient(agentId: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(agentId)) next.delete(agentId);
      else next.add(agentId);
      return next;
    });
  }

  // Step 3: build the disclosure preview for the chosen recipients. Requests all
  // confirmed fact keys so the user can choose which to include; the server
  // resolves their current confirmed values and binds a preview hash.
  async function buildPreview() {
    if (!summary || !agent || selected.size === 0) return;
    setError(null);
    setPresence("thinking");
    try {
      const allConfirmed = summary.confirmed_facts.map((f) => f.key);
      const suggestedQuestion =
        questionInput.trim() ||
        "Do you handle this kind of matter, and what does a consultation involve?";
      const pv = await api.previewMandate({
        grantee_agent_id: agent.agent_id,
        matter_id: summary.inquiry.id,
        goal: goalInput.trim() || DEFAULT_GOAL,
        question: suggestedQuestion,
        recipient_agent_ids: Array.from(selected),
        message_types: ["service_query"],
        requested_fact_keys: allConfirmed,
      });
      setPreview(pv);
      setQuestionInput(suggestedQuestion);
      setSharedKeys(new Set()); // nothing pre-ticked (minimal by default)
    } catch (e) {
      setError(String(e));
    } finally {
      setPresence("idle");
    }
  }

  function toggleFact(key: string) {
    setSharedKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  // Step 4: on explicit confirmation, rebuild the package with exactly the
  // chosen facts (so the hash binds the user's selection). It is granted only if
  // it still matches what this screen showed; otherwise the current details are
  // shown and the user confirms again. Then a thread is opened ON THIS MATTER
  // and the request sent to each recipient, once. Outcomes are recorded
  // server-side and replayed from the timeline.
  async function confirmAndSend() {
    if (!summary || !agent || !preview) return;
    const matterId = summary.inquiry.id;
    const question = questionInput.trim();
    if (!question) {
      setError("Type the question you want to ask before sending.");
      return;
    }
    const shown = preview;
    const total = shown.recipients.length;
    setError(null);
    setPresence("working");
    try {
      const jobs = await sendConfirmed(api, sendAttempt, {
        agentId: agent.agent_id,
        matterId,
        shown,
        chosenKeys: Array.from(sharedKeys),
        goal: goalInput.trim() || shown.goal,
        question,
      });
      if (selectedMatter.current === matterId) resetContactFlow();
      await refreshMatter(matterId, true);
      // Wait for the durable worker; then replay the recorded outcomes.
      const settled = await Promise.all(jobs.map((j) => waitForJob(j)));
      await refreshMatter(matterId, true);
      if (selectedMatter.current === matterId
        && settled.some((s) => s.state !== "done" && s.state !== "failed")) {
        note({
          kind: "system",
          text: "Some requests are still being processed. Reload the matter to see their replies.",
        });
      }
    } catch (e) {
      if (selectedMatter.current !== matterId) return;
      if (isPreviewChanged(e)) {
        await showCurrentPreview(matterId, shown);
        return;
      }
      const sent = sentCount(sendAttempt.current);
      setError(sent > 0
        ? `${String(e)} — ${sent} of ${total} requests were sent. Confirm again to send the rest; nothing is sent twice.`
        : String(e));
      // Show what did go out, so the next step is not a guess.
      if (sent > 0) refreshMatter(matterId, true).catch(() => undefined);
    } finally {
      setPresence("idle");
    }
  }

  // Something the user was shown is no longer true. Redraw the preview from live
  // state and leave the decision with them: nothing was granted or sent.
  async function showCurrentPreview(matterId: string, shown: MandatePreview) {
    if (!agent) return;
    try {
      const current = await api.summary(matterId);
      const pv = await api.previewMandate({
        grantee_agent_id: agent.agent_id,
        matter_id: matterId,
        goal: goalInput.trim() || shown.goal,
        question: questionInput.trim(),
        recipient_agent_ids: shown.recipients.map((r) => r.agent_id),
        message_types: shown.message_types,
        requested_fact_keys: current.confirmed_facts.map((f) => f.key),
      });
      if (selectedMatter.current !== matterId) return;
      setSummary(current);
      setPreview(pv);
      setSharedKeys((ticked) => keptSelection(shown, pv, ticked));
      setError(
        "Nothing was sent. A fact, a recipient or a limit changed after this preview " +
        "was opened. It now shows the current details: review them and confirm again."
      );
    } catch (e) {
      if (selectedMatter.current !== matterId) return;
      resetContactFlow();
      setError(
        "Nothing was sent. The details changed after the preview was opened and it " +
        `could not be rebuilt: ${String(e)}`
      );
    }
  }

  if (mode === "professional") {
    return (
      <div className="app app-single">
        <div className="mode-switch">
          <button className="link-btn" onClick={() => setMode("user")}>
            &larr; Back to my agent
          </button>
        </div>
        <ProfessionalConsole />
      </div>
    );
  }

  const needsJurisdiction = summary != null && !summary.inquiry.jurisdiction;
  const items = [...serverItems, ...localNotes];
  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">Recourse</div>
        <button className="link-btn" onClick={() => setMode("professional")}>
          For lawyers &rarr;
        </button>
        {summary && (
          <button className="link-btn" onClick={backToMatters}>
            &larr; All matters
          </button>
        )}
        {summary && (
          <button
            className="link-btn"
            onClick={() => openMatter(summary.inquiry.id)}
          >
            Refresh timeline
          </button>
        )}
        {summary && (
          <button
            className="link-btn facts-toggle"
            aria-expanded={factsOpen}
            aria-controls="matter-facts"
            onClick={() => setFactsOpen(true)}
          >
            Matter facts
            {summary.open_questions.length > 0
              ? ` · ${summary.open_questions.length} to review`
              : ""}
          </button>
        )}
        {agent && (
          <AgentPresence
            name={agent.display_name}
            presence={conversation.pending?.state === "running" ? "working" :
              conversation.pending ? "waiting" : presence}
            detail="Your personal legal agent"
          />
        )}
        {coverage && (
          <div className="coverage-note">
            <div className="coverage-title">Coverage</div>
            <p>{coverage.note}</p>
          </div>
        )}
      </aside>
      <main className="matter">
        {!summary ? (
          <div className="empty-state">
            <h1>Your legal agent</h1>
            <p>
              Describe a problem once. Your agent remembers it, researches it, and
              can coordinate with professional agents on your behalf — under a
              mandate you approve.
            </p>
            {matters && matters.length > 0 && (
              <div className="matter-list">
                <h2>Your matters</h2>
                {matters.map((m) => (
                  <button
                    key={m.id}
                    className="matter-item"
                    onClick={() => openMatter(m.id)}
                  >
                    <span className="matter-title">
                      {m.topic ?? "Untitled matter"}
                      {m.jurisdiction ? ` · ${m.jurisdiction}` : ""}
                    </span>
                    <span className="muted">
                      Opened {new Date(m.created_at).toLocaleString()}
                    </span>
                  </button>
                ))}
              </div>
            )}
            <button className="primary" onClick={startMatter}>
              Describe a new problem
            </button>
            {error && <p className="error">{error}</p>}
          </div>
        ) : (
          <>
            <MatterTimeline items={items} />
            {needsJurisdiction && <JurisdictionConfirmation
              key={summary.inquiry.id}
              candidates={summary.open_questions.filter((f) => f.key === "jurisdiction")}
              onConfirm={confirmFact}
              onReject={rejectFact}
            />}
            {preview ? (
              <DisclosurePreview
                preview={preview}
                goal={goalInput}
                question={questionInput}
                onGoalChange={setGoalInput}
                onQuestionChange={setQuestionInput}
                sharedKeys={sharedKeys}
                onToggleFact={toggleFact}
                onConfirm={confirmAndSend}
                onCancel={() => {
                  setPreview(null);
                  setPresence("idle");
                }}
                busy={presence === "working"}
              />
            ) : registry ? (
              <div className="recipient-picker">
                <h2>Choose who to contact</h2>
                <p className="muted">
                  Only verified, published professional agents are listed.
                </p>
                {registry.map((r) => (
                  <label key={r.agent_id} className="recipient-option">
                    <input
                      type="checkbox"
                      checked={selected.has(r.agent_id)}
                      onChange={() => toggleRecipient(r.agent_id)}
                    />
                    <span className="recipient-name">{r.display_name}</span>
                    <span className="muted">
                      AI agent for {r.owner_display_name} ·{" "}
                      {r.jurisdictions.join(", ") || "—"}
                    </span>
                  </label>
                ))}
                <div className="disclosure-actions">
                  <button
                    className="secondary"
                    onClick={() => {
                      setRegistry(null);
                      setSelected(new Set());
                    }}
                  >
                    Cancel
                  </button>
                  <button
                    className="primary"
                    onClick={buildPreview}
                    disabled={selected.size === 0}
                  >
                    Review what you'll share
                  </button>
                </div>
              </div>
            ) : (
              <div className="composer">
                {conversation.pending && <div role="status" aria-live="polite">
                  <p>{conversation.pending.state === "paused" ? "Response paused." :
                    conversation.pending.state === "running" ?
                      "Your agent is preparing a response. You can leave and return to this matter." :
                      "Your message is saved and waiting to be processed. You can leave and return."}</p>
                  <button onClick={() => conversation.control(
                    conversation.pending?.state === "paused" ? "resume" : "pause"
                  ).catch((e) => setError(String(e)))}>
                    {conversation.pending.state === "paused" ? "Resume response" : "Pause response"}
                  </button>
                  <button onClick={() => conversation.control("cancel").catch((e) => setError(String(e)))}>
                    Cancel response
                  </button>
                </div>}
                {conversation.requests[0]?.state === "failed" && <p role="status">
                  The response could not be completed. Your message is saved; you can send a new message.
                </p>}
                {conversation.error && <div role="alert">
                  <p>Response status could not be refreshed.</p>
                  <button onClick={conversation.refresh}>Check again</button>
                </div>}
                <input
                  value={input}
                  disabled={Boolean(conversation.pending) || presence === "working"}
                  placeholder="Tell your agent what happened…"
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && send()}
                />
                <button className="primary" onClick={send}
                  disabled={Boolean(conversation.pending) || presence === "working" || !input.trim()}>
                  Send
                </button>
                {needsJurisdiction ? (
                  <p className="muted">
                    Confirm jurisdiction in the conversation before contacting professional agents.
                  </p>
                ) : (
                  <button className="secondary" onClick={openRecipientPicker}>
                    Contact professional agents
                  </button>
                )}
              </div>
            )}
            {error && <p className="error">{error}</p>}
          </>
        )}
      </main>
      {summary && (
        <FactsPanel
          confirmed={summary.confirmed_facts}
          candidates={summary.open_questions}
          notice={factNotice}
          onConfirm={confirmFact}
          onReject={rejectFact}
          onCorrect={correctFact}
          open={factsOpen}
          onClose={() => setFactsOpen(false)}
          error={error}
        />
      )}
    </div>
  );
}
