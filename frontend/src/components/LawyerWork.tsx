import { useEffect, useRef, useState } from "react";
import { UserSearch } from "lucide-react";
import {
  api,
  type ClientScreeningView,
  type FactView,
  type LawyerMatch,
  type MatterDocument,
} from "../lib/api";
import { documentName } from "../lib/documentNames";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";
import { ScreeningStep, screeningStatusText } from "./ScreeningStep";
import { DirectChatPanel } from "./DirectChatPanel";
import { SharedFilesPanel } from "./SharedFilesPanel";
import { ConsultationPanel } from "./ConsultationPanel";

export interface LawyerWorkApi {
  lawyerMatches: (matterId: string | null, q?: string) => Promise<{ matches: LawyerMatch[] }>;
  listMatterScreenings: (matterId: string) => Promise<{ screenings: ClientScreeningView[] }>;
}

export interface LawyerOption { agent_id: string; display_name: string }

// Lawyers this matter can work with: those suggested for it, plus anyone it
// already sent a conflict check to (who may no longer be suggested).
export function lawyerOptions(matches: LawyerMatch[], screenings: ClientScreeningView[]): LawyerOption[] {
  const options = new Map<string, LawyerOption>();
  for (const s of screenings) options.set(s.recipient_agent_id, { agent_id: s.recipient_agent_id, display_name: "Lawyer's agent" });
  for (const m of matches) options.set(m.agent_id, { agent_id: m.agent_id, display_name: m.display_name });
  // Ones already in progress first, then the suggestions in their order.
  const started = new Set(screenings.map((s) => s.recipient_agent_id));
  return Array.from(options.values()).sort((a, b) => Number(started.has(b.agent_id)) - Number(started.has(a.agent_id)));
}

// The newest conflict check with this lawyer, if any.
export function latestScreening(screenings: ClientScreeningView[], agentId: string): ClientScreeningView | null {
  // The API lists a matter's screenings newest first.
  return screenings.find((s) => s.recipient_agent_id === agentId) ?? null;
}

// Everything a client does with one chosen lawyer on this matter, in the order
// the platform requires it: a conflict check first, then files, a direct chat
// or a consultation request, each with its own preview and approval.
export function LawyerWork({ matterId, jurisdictionConfirmed, confirmedFacts, documents, onContact, focus, client = api }: {
  matterId: string;
  // Opens with this lawyer chosen, e.g. after a held request or "Reply to…".
  focus?: { agentId: string; name?: string; step: "check" | "chat"; n: number } | null;
  jurisdictionConfirmed: boolean;
  confirmedFacts: FactView[];
  documents: MatterDocument[];
  // Opens the contact stepper in the chat with this lawyer chosen.
  onContact?: (agentId: string) => void;
  client?: LawyerWorkApi;
}) {
  const [matches, setMatches] = useState<LawyerMatch[] | null>(null);
  const [screenings, setScreenings] = useState<ClientScreeningView[]>([]);
  const [chosen, setChosen] = useState(focus?.agentId ?? "");
  useEffect(() => { if (focus?.agentId) setChosen(focus.agentId); }, [focus?.agentId, focus?.n]);
  const [error, setError] = useState("");
  const live = useRef(true);

  async function load() {
    try {
      const [m, s] = await Promise.all([
        client.lawyerMatches(matterId).catch(() => ({ matches: [] as LawyerMatch[] })),
        client.listMatterScreenings(matterId),
      ]);
      if (!live.current) return;
      setMatches(m.matches);
      setScreenings(s.screenings);
      setError("");
    } catch (e) {
      if (live.current) { setMatches((current) => current ?? []); setError(String(e).replace(/^Error: /, "")); }
    }
  }
  useEffect(() => {
    live.current = true;
    if (jurisdictionConfirmed) void load();
    return () => { live.current = false; };
  }, [matterId, jurisdictionConfirmed]);

  if (!jurisdictionConfirmed) {
    return <p className="inspector-empty">Confirm this matter's jurisdiction first. Then you can work with a lawyer here.</p>;
  }
  if (matches === null) return <Skeleton label="Loading lawyers for this matter" variant="lines" />;

  const options = lawyerOptions(matches, screenings);
  if (focus?.agentId && !options.some((o) => o.agent_id === focus.agentId)) {
    options.unshift({ agent_id: focus.agentId, display_name: focus.name ?? "Lawyer's agent" });
  }
  const recipient = options.find((o) => o.agent_id === chosen) ?? null;
  const screening = recipient ? latestScreening(screenings, recipient.agent_id) : null;

  return (
    <div className="lawyer-work">
      <p className="inspector-section-note">
        Work with one lawyer's agent at a time. A conflict check comes first; files, a direct chat and a
        consultation request each show exactly what is shared before you approve it.
      </p>
      {error && <p className="error" role="alert">{error}</p>}
      {options.length === 0 ? (
        <EmptyState icon={<UserSearch size={22} />} title="No lawyer to work with yet">
          Nobody listed fits this matter yet. Use “Contact a lawyer” or Find a lawyer to choose one.
        </EmptyState>
      ) : (
        <label className="field-label">Lawyer
          <select value={chosen} onChange={(e) => setChosen(e.target.value)}>
            <option value="">Choose a lawyer</option>
            {options.map((o) => {
              const s = latestScreening(screenings, o.agent_id);
              return <option key={o.agent_id} value={o.agent_id}>
                {o.display_name}{s ? ` · conflict check: ${screeningStatusText(s.status, "the firm").toLowerCase()}` : ""}
              </option>;
            })}
          </select>
        </label>
      )}
      {recipient && onContact && matches.some((m) => m.agent_id === recipient.agent_id) && (
        <div className="lawyer-work-ask">
          <p className="muted small">Start with a question to their agent. You choose what is shared, step by step.</p>
          <button type="button" className="secondary" onClick={() => onContact(recipient.agent_id)}>
            Ask {recipient.display_name} a question
          </button>
        </div>
      )}
      {recipient && <div key={recipient.agent_id} className="lawyer-work-steps">
        <details className="lawyer-work-step" open={!screening || screening.status !== "cleared" || focus?.step === "check"}>
          <summary>1 · Conflict check{screening ? ` · ${screeningStatusText(screening.status, recipient.display_name)}` : ""}</summary>
          <ScreeningStep
            matterId={matterId}
            recipientAgentId={recipient.agent_id}
            recipientDisplayName={recipient.display_name}
            initialScreening={screening}
            onUpdated={() => void load()}
          />
        </details>
        <details className="lawyer-work-step">
          <summary>2 · Share files</summary>
          <SharedFilesPanel
            matterId={matterId}
            recipient={recipient}
            cleared={screening?.status === "cleared"}
            purpose={screening?.permitted_purpose}
            filesAllowed={screening?.files_allowed}
            documents={documents}
            documentName={(id) => documentName(id) ?? "Document"}
          />
        </details>
        <details className="lawyer-work-step" open={focus?.step === "chat" && focus.agentId === recipient.agent_id && screening?.status === "cleared"}>
          <summary>3 · Direct chat</summary>
          <DirectChatPanel matterId={matterId} recipient={recipient} confirmedFacts={confirmedFacts} documents={documents}
            cleared={screening?.status === "cleared"} purpose={screening?.permitted_purpose}
            filesAllowed={screening?.files_allowed} />
        </details>
        <details className="lawyer-work-step">
          <summary>4 · Request a consultation</summary>
          <ConsultationPanel matterId={matterId} recipient={recipient} confirmedFacts={confirmedFacts}
            purpose={screening?.permitted_purpose} />
        </details>
      </div>}
    </div>
  );
}
