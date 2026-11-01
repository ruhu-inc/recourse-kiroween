import { useEffect, useState } from "react";
import { AgentPresence, type Presence } from "./components/AgentPresence";
import { MatterTimeline, type TimelineItem } from "./components/MatterTimeline";
import { ProfessionalConsole } from "./components/ProfessionalConsole";
import { api, type Coverage, type InquirySummary, type MyAgent } from "./lib/api";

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

  async function contactFirms() {
    if (!summary || !agent) return;
    setError(null);
    setPresence("thinking");
    try {
      // 1. Discover real published professional agents from the registry.
      const { agents } = await api.agentRegistry();
      if (agents.length === 0) {
        push({
          kind: "system",
          text:
            "No professional agents are published yet. A lawyer can publish one in " +
            "the professional console (For lawyers).",
        });
        setPresence("idle");
        return;
      }
      const chosen = agents.slice(0, 2);
      push({
        kind: "system",
        text:
          "Found " + chosen.length + " professional agent(s): " +
          chosen.map((a) => a.display_name).join(", ") + ".",
      });

      // 2. Approve a bounded mandate naming the chosen agents.
      const mandate = await api.grantMandate({
        grantee_agent_id: agent.agent_id,
        goal: "Ask whether they handle this and what a consultation involves",
        allowed_recipient_agent_ids: chosen.map((a) => a.agent_id),
        allowed_message_types: ["service_query"],
        shareable_fact_keys: ["topic", "jurisdiction"],
      });
      push({
        kind: "review",
        reviewer: "You",
        text:
          "Mandate approved: contact these agents with a service query, sharing only " +
          "topic and jurisdiction. No payment authority.",
      });

      // 3. For each agent: open a thread and send a real query (triggers dispatch).
      setPresence("working");
      for (const a of chosen) {
        const thread = await api.openThread(agent.agent_id, a.agent_id);
        const jurisdiction = a.jurisdictions[0] ?? "configured_jurisdiction";
        const result = await api.sendMessage(agent.agent_id, jurisdiction, {
          thread_id: thread.thread_id,
          client_message_id: `q_${a.agent_id}`,
          recipient_agent_id: a.agent_id,
          message_type: "service_query",
          purpose: "Do you handle this issue in the selected jurisdiction?",
          mandate_id: mandate.id,
          disclosed_fact_keys: ["topic", "jurisdiction"],
        });
        if (result.outcome === "answered" && result.message) {
          push({
            kind: "peer",
            sender: a.display_name,
            provenance: result.provenance,
            text: "Replied with approved service information.",
          });
        } else if (result.review_opened) {
          push({
            kind: "review",
            reviewer: a.display_name,
            text:
              "Prepared a substantive answer, held for a lawyer to review before it is sent.",
          });
        } else {
          push({
            kind: "system",
            text: a.display_name + " could not answer this request (" + result.outcome + ").",
          });
        }
      }

      setPresence("idle");
      push({
        kind: "agent",
        text:
          "I've contacted the professional agent(s) under your mandate. Answers given " +
          "directly are automated under each firm's policy; anything substantive is held " +
          "for a lawyer to review before it reaches you.",
      });
      setNetworkDone(true);
    } catch (e) {
      setError(String(e));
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
              {!networkDone && (
                <button className="secondary" onClick={contactFirms}>
                  Contact professional agents
                </button>
              )}
            </div>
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
