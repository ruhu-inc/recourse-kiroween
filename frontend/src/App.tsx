import { useEffect, useState } from "react";
import { AgentPresence, type Presence } from "./components/AgentPresence";
import { DisclosurePreview } from "./components/DisclosurePreview";
import { FactsPanel } from "./components/FactsPanel";
import { MatterTimeline, type TimelineItem } from "./components/MatterTimeline";
import { ProfessionalConsole } from "./components/ProfessionalConsole";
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
        text: str(d.reply_text, "(reply unavailable)"),
      };
    case "waiting":
      return {
        kind: "system",
        text: `${name} (AI agent for ${owner}) prepared an answer that is waiting for a lawyer to review before it is sent to you.`,
      };
    case "declined":
      return {
        kind: "system",
        text: `${name} declined to answer automatically.`,
      };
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
  const [mode, setMode] = useState<"user" | "professional">("user");
  // Contact flow state: the user picks recipients from the real registry, then
  // reviews an exact disclosure preview before anything is granted or sent.
  const [registry, setRegistry] = useState<RegistryAgent[] | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [preview, setPreview] = useState<MandatePreview | null>(null);
  const [sharedKeys, setSharedKeys] = useState<Set<string>>(new Set());
  const [jurisdictionInput, setJurisdictionInput] = useState("");
  const [goalInput, setGoalInput] = useState(DEFAULT_GOAL);
  const [questionInput, setQuestionInput] = useState("");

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

  async function refreshMatter(id: string) {
    const [s, t] = await Promise.all([api.summary(id), api.timeline(id)]);
    setSummary(s);
    setServerItems(t.turns.map(turnToItem));
  }

  function resetContactFlow() {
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
    setError(null);
    setPresence("thinking");
    try {
      const inq = await api.createInquiry({
        topic: "services_contract",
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
    if (!input.trim() || !summary) return;
    const text = input.trim();
    setInput("");
    setPresence("working");
    setError(null);
    try {
      // The turn is stored server-side; the model proposes discrete candidate
      // facts (with the quote they came from) for the user to confirm or reject.
      const reply = await api.ask(summary.inquiry.id, text);
      await refreshMatter(summary.inquiry.id);
      if (!reply.is_legal_authority) {
        setLocalNotes([
          {
            kind: "system",
            text:
              "Preparation help, not legal authority — no reviewed legal source is " +
              "attached. A professional confirms legal conclusions.",
          },
        ]);
      }
      if (reply.candidate_facts.length > 0) {
        setFactNotice(
          `${reply.candidate_facts.length} possible fact(s) found. Review them on the right before anything is shared.`
        );
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setPresence("idle");
    }
  }

  // --- Fact confirm / reject / correct --------------------------------------
  async function confirmFact(f: FactView) {
    if (!summary) return;
    try {
      await api.confirmFact(f.id);
      setFactNotice(null);
      await refreshMatter(summary.inquiry.id);
    } catch (e) {
      setError(String(e));
    }
  }

  async function rejectFact(f: FactView) {
    if (!summary) return;
    try {
      await api.rejectFact(f.id);
      setFactNotice(null);
      await refreshMatter(summary.inquiry.id);
    } catch (e) {
      setError(String(e));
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

  // Step 1: set the matter jurisdiction if it is missing. The backend takes the
  // request jurisdiction from the matter (never a client-supplied value at send
  // time); sending is blocked until the matter has one.
  async function setMatterJurisdiction() {
    if (!summary || !jurisdictionInput.trim()) return;
    setError(null);
    try {
      await api.setInquiryJurisdiction(summary.inquiry.id, jurisdictionInput.trim());
      setJurisdictionInput("");
      await refreshMatter(summary.inquiry.id);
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

  // Step 4: on explicit confirmation, re-preview with exactly the chosen facts
  // (so the hash binds the user's selection), grant the mandate from that hash,
  // then open a thread ON THIS MATTER and send the real request to each
  // recipient. Outcomes are recorded server-side and replayed from the timeline.
  async function confirmAndSend() {
    if (!summary || !agent || !preview) return;
    setError(null);
    setPresence("working");
    const matterId = summary.inquiry.id;
    try {
      const chosenKeys = Array.from(sharedKeys);
      const question = questionInput.trim();
      if (!question) {
        setError("Type the question you want to ask before sending.");
        return;
      }
      const confirmed = await api.previewMandate({
        grantee_agent_id: agent.agent_id,
        matter_id: matterId,
        goal: goalInput.trim() || preview.goal,
        question,
        recipient_agent_ids: preview.recipients.map((r) => r.agent_id),
        message_types: preview.message_types,
        requested_fact_keys: chosenKeys,
      });
      const mandate = await api.grantMandate(confirmed.preview_hash);
      const jobs: string[] = [];
      for (const r of confirmed.recipients) {
        const thread = await api.openThread(agent.agent_id, r.agent_id, matterId);
        // A unique id per user action, so a second contact to the same firm is a
        // new request rather than a dedup/conflict.
        const sent = await api.sendMessage(agent.agent_id, {
          thread_id: thread.thread_id,
          client_message_id: crypto.randomUUID(),
          recipient_agent_id: r.agent_id,
          message_type: "service_query",
          purpose: confirmed.goal,
          payload: confirmed.question,
          mandate_id: mandate.id,
          disclosed_fact_keys: chosenKeys,
        });
        if (sent.job_id) jobs.push(sent.job_id);
      }
      resetContactFlow();
      await refreshMatter(matterId);
      // Wait for the durable worker; then replay the recorded outcomes.
      const settled = await Promise.all(jobs.map((j) => waitForJob(j)));
      await refreshMatter(matterId);
      if (settled.some((s) => s.state !== "done" && s.state !== "failed")) {
        note({
          kind: "system",
          text: "Some requests are still being processed. Reload the matter to see their replies.",
        });
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setPresence("idle");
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
                {needsJurisdiction ? (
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
        />
      )}
    </div>
  );
}
