import { useEffect, useState } from "react";
import { AgentPresence, type Presence } from "./components/AgentPresence";
import { DisclosurePreview } from "./components/DisclosurePreview";
import { MatterTimeline, type TimelineItem } from "./components/MatterTimeline";
import { ProfessionalConsole } from "./components/ProfessionalConsole";
import {
  api,
  type Coverage,
  type InquirySummary,
  type MandatePreview,
  type MyAgent,
  type RegistryAgent,
  waitForJob,
} from "./lib/api";

export function App() {
  const [agent, setAgent] = useState<MyAgent | null>(null);
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [summary, setSummary] = useState<InquirySummary | null>(null);
  const [timeline, setTimeline] = useState<TimelineItem[]>([]);
  const [presence, setPresence] = useState<Presence>("idle");
  const [input, setInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<"user" | "professional">("user");
  const [networkDone, setNetworkDone] = useState(false);

  // Contact flow state: the user picks recipients from the real registry, then
  // reviews an exact disclosure preview before anything is granted or sent.
  const [registry, setRegistry] = useState<RegistryAgent[] | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [preview, setPreview] = useState<MandatePreview | null>(null);
  const [sharedKeys, setSharedKeys] = useState<Set<string>>(new Set());
  const [jurisdictionInput, setJurisdictionInput] = useState("");
  // The user edits the purpose and types the exact question in the preview.
  // A default purpose suggestion is offered; the question starts empty so the
  // user must state what to ask (the send is blocked until they do).
  const DEFAULT_GOAL =
    "Ask whether they handle this and what a consultation involves";
  const [goalInput, setGoalInput] = useState(DEFAULT_GOAL);
  const [questionInput, setQuestionInput] = useState("");

  // On load: the persistent agent and current coverage (Grok pattern: you come
  // back to the same agent, not a fresh session).
  useEffect(() => {
    api.myAgent().then(setAgent).catch((e) => setError(String(e)));
    api.coverage().then(setCoverage).catch(() => undefined);
  }, []);

  function push(item: TimelineItem) {
    setTimeline((t) => [...t, item]);
  }

  async function startMatter() {
    setError(null);
    setPresence("thinking");
    try {
      const inq = await api.createInquiry({
        topic: "services_contract",
        conversation_language: "en",
      });
      push({ kind: "system", text: `Matter opened (${inq.id.slice(0, 8)}).` });
      const s = await api.summary(inq.id);
      setSummary(s);
      setPresence("idle");
      push({
        kind: "agent",
        text:
          coverage && coverage.jurisdictions.length === 0
            ? "I can help you organise the facts and prepare for a professional. Legal answers aren't available yet — no reviewed jurisdiction is activated. Tell me what happened."
            : "Tell me what happened, and I'll research it and prepare your questions.",
      });
    } catch (e) {
      setError(String(e));
      setPresence("idle");
    }
  }

  async function send() {
    if (!input.trim() || !summary) return;
    const text = input.trim();
    setInput("");
    push({ kind: "user", text });
    setPresence("working");
    try {
      // The agent reasons through the model-agnostic provider and records the
      // message as a confirmed fact in the same call.
      const reply = await api.ask(summary.inquiry.id, text, "note");
      const s = await api.summary(summary.inquiry.id);
      setSummary(s);
      setPresence("idle");
      push({ kind: "agent", text: reply.text });
      if (!reply.is_legal_authority) {
        push({
          kind: "system",
          text:
            "Preparation help, not legal authority — no reviewed legal source is " +
            "attached. A professional confirms legal conclusions.",
        });
      }
    } catch (e) {
      setError(String(e));
      setPresence("idle");
    }
  }

  // Step 1: set the matter jurisdiction if it is missing. The backend takes the
  // request jurisdiction from the matter (never a client-supplied value at send
  // time); sending is blocked until the matter has one.
  async function setMatterJurisdiction() {
    if (!summary || !jurisdictionInput.trim()) return;
    setError(null);
    try {
      await api.setInquiryJurisdiction(summary.inquiry.id, jurisdictionInput.trim());
      const s = await api.summary(summary.inquiry.id);
      setSummary(s);
      setJurisdictionInput("");
      push({
        kind: "system",
        text: `Matter jurisdiction set to ${s.inquiry.jurisdiction}.`,
      });
    } catch (e) {
      setError(String(e));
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
      setPresence("idle");
      if (agents.length === 0) {
        push({
          kind: "system",
          text:
            "No professional agents are published yet. A lawyer can publish one in " +
            "the professional console (For lawyers).",
        });
      }
    } catch (e) {
      setError(String(e));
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
      // A sensible default question suggestion; the user edits it in the
      // preview before confirming.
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
      setPresence("idle");
    } catch (e) {
      setError(String(e));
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

  // Step 4: on explicit confirmation, re-preview with exactly the chosen facts
  // (so the hash binds the user's selection), grant the mandate from that hash,
  // then open a thread and send the real request to each recipient.
  async function confirmAndSend() {
    if (!summary || !agent || !preview) return;
    setError(null);
    setPresence("working");
    try {
      const chosenKeys = Array.from(sharedKeys);
      const question = questionInput.trim();
      if (!question) {
        setError("Type the question you want to ask before sending.");
        setPresence("idle");
        return;
      }
      // Re-preview with the user's exact selection, edited purpose and exact
      // question: the grant binds to this hash, and the send must carry exactly
      // this question.
      const confirmed = await api.previewMandate({
        grantee_agent_id: agent.agent_id,
        matter_id: summary.inquiry.id,
        goal: goalInput.trim() || preview.goal,
        question,
        recipient_agent_ids: preview.recipients.map((r) => r.agent_id),
        message_types: preview.message_types,
        requested_fact_keys: chosenKeys,
      });
      const mandate = await api.grantMandate(confirmed.preview_hash);
      push({
        kind: "review",
        reviewer: "You",
        text:
          "Mandate approved: contact " +
          confirmed.recipients.map((r) => r.display_name).join(", ") +
          " with a service query, sharing " +
          (chosenKeys.length ? chosenKeys.join(", ") : "no facts") +
          ". Jurisdiction " +
          confirmed.jurisdiction +
          ". No payment authority.",
      });

      for (const r of confirmed.recipients) {
        const thread = await api.openThread(agent.agent_id, r.agent_id);
        // A unique id per user action, stable across retries of this same
        // action, so a second contact to the same firm is a new request rather
        // than a dedup/conflict.
        const clientMessageId = crypto.randomUUID();
        const sent = await api.sendMessage(agent.agent_id, {
          thread_id: thread.thread_id,
          client_message_id: clientMessageId,
          recipient_agent_id: r.agent_id,
          message_type: "service_query",
          purpose: confirmed.goal,
          payload: confirmed.question,
          mandate_id: mandate.id,
          disclosed_fact_keys: chosenKeys,
        });
        if (!sent.job_id) continue;
        const result = await waitForJob(sent.job_id);
        renderJobResult(r, result);
      }

      setPreview(null);
      setRegistry(null);
      setSelected(new Set());
      setGoalInput(DEFAULT_GOAL);
      setQuestionInput("");
      setNetworkDone(true);
      setPresence("idle");
    } catch (e) {
      setError(String(e));
      setPresence("idle");
    }
  }

  function renderJobResult(
    recipient: { agent_id: string; display_name: string; owner_display_name: string },
    result: Awaited<ReturnType<typeof waitForJob>>
  ) {
    const name = result.responding_agent_display_name ?? recipient.display_name;
    const owner =
      result.responding_owner_display_name ?? recipient.owner_display_name;
    if (result.outcome === "answered" && result.reply_text) {
      // Show the REAL reply text with its real attribution — no canned stand-in.
      push({
        kind: "peer",
        sender: name,
        ownerDisplayName: owner,
        agentType: result.responding_agent_type,
        provenance: result.provenance,
        text: result.reply_text,
      });
    } else if (result.waiting_for_review) {
      push({
        kind: "system",
        text: `${name} (AI agent for ${owner}) prepared an answer that is now waiting for a lawyer to review before it is sent to you.`,
      });
    } else if (result.outcome === "declined") {
      push({
        kind: "system",
        text: `${name} declined to answer automatically${result.reason ? `: ${result.reason}` : "."
          }`,
      });
    } else if (result.state === "failed" || result.outcome === "failed") {
      push({
        kind: "system",
        text: `${name} could not process the request${result.reason ? `: ${result.reason}` : "."
          }`,
      });
    } else {
      push({
        kind: "system",
        text: `${name}: ${result.outcome ?? result.state}.`,
      });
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

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">Recourse</div>
        <button className="link-btn" onClick={() => setMode("professional")}>
          For lawyers &rarr;
        </button>
        {agent && (
          <AgentPresence
            name={agent.display_name}
            presence={presence}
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
            <button className="primary" onClick={startMatter}>
              Describe a problem
            </button>
            {error && <p className="error">{error}</p>}
          </div>
        ) : (
          <>
            <MatterTimeline items={timeline} />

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
                <input
                  value={input}
                  placeholder="Tell your agent what happened…"
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && send()}
                />
                <button className="primary" onClick={send}>
                  Send
                </button>
                {!networkDone &&
                  (needsJurisdiction ? (
                    <div className="jurisdiction-gate">
                      <span className="muted">
                        Set the matter jurisdiction to contact a professional:
                      </span>
                      <input
                        value={jurisdictionInput}
                        placeholder="e.g. lagos"
                        onChange={(e) => setJurisdictionInput(e.target.value)}
                      />
                      <button
                        className="secondary"
                        onClick={setMatterJurisdiction}
                        disabled={!jurisdictionInput.trim()}
                      >
                        Set jurisdiction
                      </button>
                    </div>
                  ) : (
                    <button className="secondary" onClick={openRecipientPicker}>
                      Contact professional agents
                    </button>
                  ))}
              </div>
            )}

            {error && <p className="error">{error}</p>}
          </>
        )}
      </main>
      {summary && (
        <aside className="facts-panel">
          <div className="panel-title">Matter facts</div>
          {summary.confirmed_facts.length === 0 && (
            <p className="muted">No confirmed facts yet.</p>
          )}
          {summary.confirmed_facts.map((f) => (
            <div key={f.id} className="fact">
              <span className="fact-key">{f.key}</span>
              <span className="fact-value">{f.value}</span>
            </div>
          ))}
          {summary.open_questions.length > 0 && (
            <>
              <div className="panel-subtitle">Awaiting confirmation</div>
              {summary.open_questions.map((f) => (
                <div key={f.id} className="fact candidate">
                  <span className="fact-key">{f.key}</span>
                  <span className="fact-value">{f.value}</span>
                </div>
              ))}
            </>
          )}
        </aside>
      )}
    </div>
  );
}
