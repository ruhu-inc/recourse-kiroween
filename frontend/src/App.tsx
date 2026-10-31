import { useEffect, useState } from "react";
import { AgentPresence, type Presence } from "./components/AgentPresence";
import { MatterTimeline, type TimelineItem } from "./components/MatterTimeline";
import { api, type Coverage, type InquirySummary, type MyAgent } from "./lib/api";

export function App() {
  const [agent, setAgent] = useState<MyAgent | null>(null);
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [summary, setSummary] = useState<InquirySummary | null>(null);
  const [timeline, setTimeline] = useState<TimelineItem[]>([]);
  const [presence, setPresence] = useState<Presence>("idle");
  const [input, setInput] = useState("");
  const [error, setError] = useState<string | null>(null);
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
      // 1. Two independently-owned demonstration firm agents.
      const { firms } = await api.seedDemoFirms();
      const [firmA, firmB] = firms;
      push({
        kind: "system",
        text: `Found two independent professional agents: ${firmA.display_name} and ${firmB.display_name}.`,
      });

      // 2. The user approves a bounded mandate (named recipients, limited facts).
      const mandate = await api.grantMandate({
        grantee_agent_id: agent.agent_id,
        goal: "Ask two firms whether they handle this and what a consultation involves",
        allowed_recipient_agent_ids: [firmA.agent_id, firmB.agent_id],
        allowed_message_types: ["service_query"],
        shareable_fact_keys: ["topic", "jurisdiction"],
      });
      push({
        kind: "review",
        reviewer: "You",
        text:
          "Mandate approved: contact these two firms with a service query. Share only " +
          "topic and jurisdiction. No payment authority.",
      });

      // 3. Open a thread to each firm and send an authenticated, mandate-bounded query.
      setPresence("working");
      const threads = [];
      for (const firm of [firmA, firmB]) {
        const thread = await api.openThread(agent.agent_id, firm.agent_id);
        threads.push(thread);
        await api.sendMessage(agent.agent_id, {
          thread_id: thread.thread_id,
          client_message_id: `q_${firm.agent_id}`,
          recipient_agent_id: firm.agent_id,
          message_type: "service_query",
          purpose: "Do you handle this issue in the selected jurisdiction?",
          mandate_id: mandate.id,
          disclosed_fact_keys: ["topic", "jurisdiction"],
        });
        push({
          kind: "system",
          text: `Authenticated service query sent to ${firm.display_name}.`,
        });
      }

      setPresence("waiting");

      // Firm A replies automatically under policy (service information).
      const replyA = await api.firmReply({
        thread_id: threads[0].thread_id,
        firm_agent_id: firmA.agent_id,
        client_message_id: `reply_${firmA.agent_id}`,
        kind: "service_information",
        purpose: "Yes, we handle this in the selected jurisdiction.",
      });
      if (replyA.message) {
        push({
          kind: "peer",
          sender: firmA.display_name,
          provenance: replyA.message.provenance,
          text: "Yes, we handle this issue. An initial consultation reviews your documents and options.",
        });
      }

      // Firm B needs a lawyer to review a substantive strategy response.
      const replyB = await api.firmReply({
        thread_id: threads[1].thread_id,
        firm_agent_id: firmB.agent_id,
        client_message_id: `reply_${firmB.agent_id}`,
        kind: "review_request",
        purpose: "A substantive strategy response requires lawyer review.",
        substantive_content: "Detailed strategy advice for this matter.",
      });
      if (replyB.review_gate) {
        push({
          kind: "review",
          reviewer: firmB.display_name,
          text:
            "Prepared a substantive response but it is held for a lawyer to review before " +
            "it is sent. Status: " + replyB.review_gate.state + ".",
        });
      }

      setPresence("idle");
      push({
        kind: "agent",
        text:
          firmA.display_name + " answered directly from approved service information. " +
          firmB.display_name + " prepared a substantive answer that is waiting for a lawyer " +
          "to review it — I won't treat it as advice until a professional approves it. " +
          "You can pick a professional and approve a final package when you're ready.",
      });
      setNetworkDone(true);
    } catch (e) {
      setError(String(e));
      setPresence("idle");
    }
  }

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">Recourse</div>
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
