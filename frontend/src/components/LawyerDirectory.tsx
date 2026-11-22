// Find a lawyer, served by the app: it starts from what you have told it about
// your matter (where it applies, what it is about, the facts you confirmed and
// your own messages) and suggests verified lawyers and firms, saying why each
// one fits. You can also describe what you need in your own words. Searching
// shares nothing with anyone; contacting a lawyer goes through your agent and
// you approve exactly what is shared.
import { friendlyError } from "../lib/errors";
import { useEffect, useState } from "react";
import { Check, Search, UserSearch } from "lucide-react";
import { Avatar } from "./Avatar";
import { AgentDomains } from "./HandleField";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";
import { api, type LawyerMatches, type MatterItem, type RegistryAgent } from "../lib/api";
import { matterTitle } from "../lib/matters";

export function LawyerDirectory({ matters, currentMatterId, onAsk, initialQuery }: {
  matters: MatterItem[];
  currentMatterId: string | null;
  // `matterId` null means: start a new chat about it first.
  onAsk: (agent: RegistryAgent, matterId: string | null) => void;
  // A search to start with, such as "@hale-okafor" from a public page's link.
  initialQuery?: string;
}) {
  // Suggestions start from the open matter, or the most recent one, until the
  // person picks another (undefined: not picked yet, so follow the matters as
  // they load).
  const [picked, setBasis] = useState<string | null | undefined>(undefined);
  const basis = picked !== undefined ? picked : currentMatterId ?? matters[0]?.id ?? null;
  const [draft, setDraft] = useState(initialQuery ?? "");
  const [query, setQuery] = useState(initialQuery ?? "");
  const [result, setResult] = useState<LawyerMatches | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setResult(null); setError(null);
    api.lawyerMatches(basis, query).then((r) => live && setResult(r)).catch((e) => live && setError(friendlyError(e)));
    return () => { live = false; };
  }, [basis, query]);

  const basisMatter = matters.find((m) => m.id === basis) ?? null;
  return (
    <div className="directory">
      <header className="directory-head">
        <h1>Find a lawyer</h1>
        <p className="muted">
          Suggestions come from what you've told Recourse about your matter. Searching shares nothing;
          if you contact someone, you approve exactly what is shared first.
        </p>
      </header>
      <form className="directory-search" role="search" onSubmit={(e) => { e.preventDefault(); setQuery(draft); }}>
        <Search size={18} aria-hidden="true" />
        <input type="search" aria-label="Describe what you need" value={draft}
          placeholder="Describe what you need, or search @handle"
          onChange={(e) => { setDraft(e.target.value); if (!e.target.value) setQuery(""); }} />
        <button className="primary">Search</button>
      </form>
      {matters.length > 0 && <div className="basis-row" role="group" aria-label="Suggest lawyers for">
        <span className="small muted">Suggest for</span>
        {matters.slice(0, 6).map((m) => (
          <button key={m.id} className="chip" aria-pressed={basis === m.id} onClick={() => setBasis(m.id)}>
            {matterTitle(m)}
          </button>
        ))}
        <button className="chip" aria-pressed={basis === null} onClick={() => setBasis(null)}>My search only</button>
      </div>}

      {error && <p className="error" role="alert">{error}</p>}
      {!result && !error && <Skeleton label="Finding lawyers for you" variant="cards" count={3} />}
      {result && result.matches.length > 0 && <p className="directory-summary" role="status">{summaryLine(result, basisMatter)}</p>}
      {result && result.matches.length === 0 && (
        hadSomethingToMatch(result) ? (
          <EmptyState icon={<UserSearch size={22} />} title="Nothing matched">
            No listed lawyer or firm matches {result.query ? `“${result.query}”` : "this matter"} yet.
            Try different words, or choose “My search only”.
          </EmptyState>
        ) : (
          <EmptyState icon={<UserSearch size={22} />} title="No lawyers or firms listed yet">
            Only lawyers and firms whose practice has been verified, and whose agent is published, are listed.
          </EmptyState>
        )
      )}
      <ul className="directory-list">
        {result?.matches.map((a) => (
          <li key={a.agent_id} className="directory-card">
            <Avatar kind="agent" name={a.display_name} seed={a.agent_id} size="lg" />
            <div className="directory-card-body">
              <p className="directory-name">
                {a.display_name}
                {a.handle && <span className="agent-handle">@{a.handle}</span>}
                {a.verified && <span className="badge verified">Verified</span>}
              </p>
              <p className="muted small">
                AI agent for {a.owner_display_name}
                {a.agent_type ? ` · ${a.agent_type === "firm" ? "Law firm" : "Lawyer"}` : ""}
                <AgentDomains firmHandle={a.firm_handle} domains={a.domains} />
              </p>
              {a.reasons.length > 0 && <ul className="match-reasons" aria-label="Why it was suggested">
                {a.reasons.map((r) => <li key={r}><Check size={14} aria-hidden="true" />{r}</li>)}
              </ul>}
              <div className="tag-row" aria-label="Areas of law">
                {a.practice_areas.map((p) => <span key={p} className="tag">{p.replaceAll("_", " ")}</span>)}
                {a.jurisdictions.map((j) => <span key={j} className="tag tag-place">{j}</span>)}
              </div>
            </div>
            <div className="directory-actions">
              <button className="primary" onClick={() => onAsk(a, basis)}>
                {basisMatter ? "Ask about this matter" : "Ask about a new matter"}
              </button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

// True when the request had something to match on, so an empty list means
// "nothing matched" rather than "nobody is listed" (Requirement 3).
export function hadSomethingToMatch(r: LawyerMatches): boolean {
  return Boolean(r.query.trim() || r.matter_jurisdiction || r.matter_topic);
}
// One sentence on what the suggestions are based on, in the person's terms.
export function summaryLine(r: LawyerMatches, matter: MatterItem | null): string {
  const n = r.matches.length;
  const count = `${n} ${n === 1 ? "lawyer or firm" : "lawyers and firms"}`;
  const place = r.matter_jurisdiction;
  const about = matter ? `“${matterTitle(matter)}”` : null;
  if (r.query && about) return `${count} for “${r.query}”, with your matter ${about} in mind.`;
  if (r.query) return `${count} for “${r.query}”.`;
  if (about) return `Based on your matter ${about}${place ? ` in ${place}` : ""}: ${count} who may help.`;
  return `${count} listed.`;
}
