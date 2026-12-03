// Find a lawyer, served by the app: it starts from what you have told it about
// your matter (where it applies, what it is about, the facts you confirmed and
// your own messages) and suggests verified lawyers and firms, saying why each
// one fits. You can also describe what you need in your own words. Searching
// shares nothing with anyone; contacting a lawyer goes through your agent and
// you approve exactly what is shared.
import { friendlyError } from "../lib/errors";
import { useEffect, useState } from "react";
import { Check, Search, UserSearch } from "lucide-react";
import { t, useT } from "../i18n/i18n";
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

  const tr = useT();
  const basisMatter = matters.find((m) => m.id === basis) ?? null;
  return (
    <div className="directory">
      <header className="directory-head">
        <h1>{tr("directory.title")}</h1>
        <p className="muted">
          {tr("directory.subtitle")}
        </p>
      </header>
      <form className="directory-search" role="search" onSubmit={(e) => { e.preventDefault(); setQuery(draft); }}>
        <Search size={18} aria-hidden="true" />
        <input type="search" aria-label={tr("directory.searchLabel")} value={draft}
          placeholder={tr("directory.searchPlaceholder")}
          onChange={(e) => { setDraft(e.target.value); if (!e.target.value) setQuery(""); }} />
        <button className="primary">{tr("directory.searchButton")}</button>
      </form>
      {matters.length > 0 && <div className="basis-row" role="group" aria-label={tr("directory.suggestForAria")}>
        <span className="small muted">{tr("directory.suggestFor")}</span>
        {matters.slice(0, 6).map((m) => (
          <button key={m.id} className="chip" aria-pressed={basis === m.id} onClick={() => setBasis(m.id)}>
            {matterTitle(m)}
          </button>
        ))}
        <button className="chip" aria-pressed={basis === null} onClick={() => setBasis(null)}>{tr("directory.mySearchOnly")}</button>
      </div>}

      {error && <p className="error" role="alert">{error}</p>}
      {!result && !error && <Skeleton label={tr("directory.loading")} variant="cards" count={3} />}
      {result && result.matches.length > 0 && <p className="directory-summary" role="status">{summaryLine(result, basisMatter)}</p>}
      {result && result.matches.length === 0 && (
        hadSomethingToMatch(result) ? (
          <EmptyState icon={<UserSearch size={22} />} title={tr("directory.nothingMatchedTitle")}>
            {result.query
              ? tr("directory.nothingMatchedQuery", { query: result.query })
              : tr("directory.nothingMatchedMatter")}
          </EmptyState>
        ) : (
          <EmptyState icon={<UserSearch size={22} />} title={tr("directory.noLawyersTitle")}>
            {tr("directory.noLawyersBody")}
          </EmptyState>
        )
      )}
      <ul className="directory-list">
        {result?.matches.map((a) => {
          // Lead with the lawyer or firm, not their agent's name (manual test K11).
          const name = a.owner_display_name?.trim() || a.display_name;
          const areas = notInReasons(a.practice_areas.map((p) => p.replaceAll("_", " ")), a.reasons);
          const places = notInReasons(a.jurisdictions, a.reasons);
          return (
          <li key={a.agent_id} className="directory-card">
            <Avatar kind="agent" name={name} seed={a.agent_id} size="lg" />
            <div className="directory-card-body">
              <p className="directory-name">
                {name}
                {a.handle && <bdi dir="ltr" className="agent-handle">@{a.handle}</bdi>}
                {a.verified && <span className="badge verified">{tr("directory.verified")}</span>}
              </p>
              <p className="muted small">
                {a.agent_type ? `${a.agent_type === "firm" ? tr("directory.lawFirm") : tr("directory.lawyer")} · ` : ""}
                {tr("directory.agentRepliesFirst")}
                <AgentDomains firmHandle={a.firm_handle} domains={a.domains} />
              </p>
              {a.reasons.length > 0 && <ul className="match-reasons" aria-label={tr("directory.whySuggested")}>
                {a.reasons.map((r) => <li key={r}><Check size={14} aria-hidden="true" />{r}</li>)}
              </ul>}
              {areas.length + places.length > 0 && <div className="tag-row" aria-label={tr("directory.areasOfLaw")}>
                {areas.map((p) => <span key={p} className="tag">{p}</span>)}
                {places.map((j) => <span key={j} className="tag tag-place">{j}</span>)}
              </div>}
            </div>
            <div className="directory-actions">
              <button className="primary" onClick={() => onAsk(a, basis)}>
                {basisMatter ? tr("directory.askThisMatter") : tr("directory.askNewMatter")}
              </button>
            </div>
          </li>
          );
        })}
      </ul>
    </div>
  );
}

// Tags the reasons already name ("Handles tenancy" then a "tenancy" tag) are left out.
export function notInReasons(tags: string[], reasons: string[]): string[] {
  const said = reasons.join(" ").toLowerCase();
  return tags.filter((tag) => !said.includes(tag.toLowerCase()));
}

// True when the request had something to match on, so an empty list means
// "nothing matched" rather than "nobody is listed" (Requirement 3).
export function hadSomethingToMatch(r: LawyerMatches): boolean {
  return Boolean(r.query.trim() || r.matter_jurisdiction || r.matter_topic);
}
// One sentence on what the suggestions are based on, in the person's terms.
export function summaryLine(r: LawyerMatches, matter: MatterItem | null): string {
  const n = r.matches.length;
  const count = t("directory.listedCount", { count: n });
  const place = r.matter_jurisdiction;
  const about = matter ? matterTitle(matter) : null;
  if (r.query && about) return t("directory.summaryQueryMatter", { count, query: r.query, matter: about });
  if (r.query) return t("directory.summaryQuery", { count, query: r.query });
  if (about) {
    return place
      ? t("directory.summaryMatterPlace", { count, matter: about, place })
      : t("directory.summaryMatter", { count, matter: about });
  }
  return t("directory.summaryListed", { count });
}
