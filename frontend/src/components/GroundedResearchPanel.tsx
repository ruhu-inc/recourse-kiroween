import { friendlyError } from "../lib/errors";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  Clock,
  ExternalLink,
  Globe,
  Search,
  ShieldCheck,
} from "lucide-react";
import "../styles/ux-research.css";
import { publicSourceCodesFor } from "../lib/publicSources";
import {
  SUPPORTED_JURISDICTION_CODES,
  formatAdapterKey,
  formatAdapterStatus,
  formatDeadlineDays,
  formatJurisdictionLabel,
  formatRedactions,
  getJurisdictionsCatalog,
  isVerifiedOfficialCorpus,
  provenanceLabel,
  provenanceTone,
  runGroundedResearch,
  safeExternalUrl,
  type AuthorityHit,
  type GroundedResearchResponse,
  type JurisdictionsCatalogResponse,
} from "../lib/groundedResearchApi";

export interface GroundedResearchPanelProps {
  matterId: string;
  defaultJurisdiction?: string | null;
  defaultTopic?: string | null;
}

const SOURCE_NAMES: Record<string, string> = {
  ecfr: "eCFR",
  eurlex: "EUR-Lex",
  eur_lex: "EUR-Lex",
  courtlistener: "CourtListener",
  legislation_gov_uk: "legislation.gov.uk",
  google_search_grounding: "Google Search",
};

function sourceName(key: string): string {
  return SOURCE_NAMES[key.trim().toLowerCase()] ?? formatAdapterKey(key);
}

function AuthorityHitCard({ hit }: { hit: AuthorityHit }) {
  const safeHref = safeExternalUrl(hit.url);
  const tone = provenanceTone(hit.provenance);
  const verifiedOfficial = isVerifiedOfficialCorpus(hit);

  return (
    <li className="gr-hit-card">
      <div className="gr-badge-row">
        <span className={`gr-pill gr-pill-${tone}`}>
          {provenanceLabel(hit.provenance)}
        </span>
        <span className="gr-pill gr-pill-neutral">
          {formatJurisdictionLabel(hit.jurisdiction)}
        </span>
        {!verifiedOfficial && (
          <span className="gr-pill gr-pill-warn">Non-binding pointer</span>
        )}
      </div>

      <h4 className="gr-hit-title">
        {safeHref ? (
          <a
            className="gr-hit-link"
            href={safeHref}
            target="_blank"
            rel="noreferrer noopener"
          >
            <span>{hit.title}</span>
            <ExternalLink size={13} aria-hidden="true" />
          </a>
        ) : (
          <span>{hit.title}</span>
        )}
      </h4>

      <div className="gr-hit-citation">{hit.citation}</div>
      <p className="gr-hit-snippet">{hit.snippet}</p>

      <div className="gr-hit-footer">
        <span>From {sourceName(hit.source_api)}</span>
        {hit.published_date && <span>Published: {hit.published_date}</span>}
        {!safeHref && <span>Link not shown (unsafe address)</span>}
      </div>
    </li>
  );
}

export function GroundedResearchPanel({
  matterId,
  defaultJurisdiction,
  defaultTopic,
}: GroundedResearchPanelProps) {
  const queryInputId = useId();
  const topicInputId = useId();
  const groundingCheckId = useId();

  const [catalog, setCatalog] = useState<JurisdictionsCatalogResponse | null>(
    null,
  );
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState<string | null>(null);

  const [selectedJurisdictions, setSelectedJurisdictions] = useState<string[]>(
    () => publicSourceCodesFor(defaultJurisdiction, SUPPORTED_JURISDICTION_CODES),
  );
  const [query, setQuery] = useState("");
  const [topic, setTopic] = useState(() => defaultTopic?.trim() ?? "");
  const [includeWebGrounding, setIncludeWebGrounding] = useState(false);

  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [result, setResult] = useState<GroundedResearchResponse | null>(null);

  const searchRunRef = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    const controller = new AbortController();
    setCatalogLoading(true);
    setCatalogError(null);

    getJurisdictionsCatalog(controller.signal)
      .then((data) => {
        if (!mountedRef.current) return;
        setCatalog(data);
        if (!data.web_grounding_enabled) {
          setIncludeWebGrounding(false);
        }
        if (defaultJurisdiction) {
          const available =
            data.jurisdictions.length > 0
              ? data.jurisdictions
              : SUPPORTED_JURISDICTION_CODES;
          const initial = publicSourceCodesFor(defaultJurisdiction, available);
          if (initial.length > 0) {
            setSelectedJurisdictions((prev) =>
              prev.length === 0 ? initial : prev,
            );
          }
        }
      })
      .catch((err) => {
        if (!mountedRef.current || controller.signal.aborted) return;
        setCatalogError(
          err instanceof Error
            ? err.message
            : "Could not load research jurisdictions.",
        );
      })
      .finally(() => {
        if (mountedRef.current) setCatalogLoading(false);
      });

    return () => {
      mountedRef.current = false;
      controller.abort();
    };
  }, [defaultJurisdiction]);

  useEffect(() => {
    setResult(null);
    setSearchError(null);
  }, [matterId]);

  useEffect(() => {
    if (defaultTopic !== undefined) {
      setTopic(defaultTopic?.trim() ?? "");
    }
  }, [defaultTopic]);

  const knownJurisdictions: readonly string[] =
    catalog && catalog.jurisdictions.length > 0
      ? catalog.jurisdictions
      : SUPPORTED_JURISDICTION_CODES;
  // With the matter's place known, only the sources that cover it are offered.
  const matterCodes = publicSourceCodesFor(defaultJurisdiction, knownJurisdictions);
  const availableJurisdictions: readonly string[] =
    defaultJurisdiction?.trim() ? matterCodes : knownJurisdictions;
  const coversMatter = !defaultJurisdiction?.trim() || matterCodes.length > 0;

  const webGroundingEnabled = catalog ? catalog.web_grounding_enabled : false;
  const publicAdaptersEnabled = catalog
    ? catalog.eu_us_legal_adapters_enabled
    : true;

  function toggleJurisdiction(code: string) {
    setSelectedJurisdictions((prev) => {
      if (prev.includes(code)) {
        return prev.filter((item) => item !== code);
      }
      if (prev.length >= 5) return prev;
      return [...prev, code];
    });
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = query.trim();
    if (!trimmed || searching) return;

    const runId = ++searchRunRef.current;
    setSearching(true);
    setSearchError(null);

    try {
      const response = await runGroundedResearch(matterId, {
        query: trimmed,
        jurisdictions:
          selectedJurisdictions.length > 0 ? selectedJurisdictions : null,
        topic: topic.trim() || null,
        include_web_grounding: webGroundingEnabled && includeWebGrounding,
      });
      if (!mountedRef.current || runId !== searchRunRef.current) return;
      setResult(response);
    } catch (err) {
      if (!mountedRef.current || runId !== searchRunRef.current) return;
      setSearchError(
        err instanceof Error ? friendlyError(err) : "Grounded research request failed.",
      );
    } finally {
      if (mountedRef.current && runId === searchRunRef.current) {
        setSearching(false);
      }
    }
  }

  const activeNotice = result?.non_binding_notice ?? catalog?.non_binding_notice;
  const formattedRedactions = result ? formatRedactions(result.redactions) : [];
  const adapterEntries = result ? Object.entries(result.adapter_statuses) : [];
  const publicApiCount = result?.provenance_summary.public_api ?? 0;
  const webGroundedCount = result?.provenance_summary.web_grounded ?? 0;

  return (
    <section
      className="gr-panel"
      aria-label="Other public legal sources"
    >
      <div className="gr-header">
        <div className="gr-title-wrap">
          <h3 className="gr-title">
            <Globe size={16} aria-hidden="true" />
            <span>Other public sources</span>
          </h3>
          <p className="gr-subtitle">
            {coversMatter
              ? "Look for pointers on public law websites. Names and other details of your matter are removed before anything is sent."
              : `None of the public law websites Recourse can search cover ${defaultJurisdiction} yet.`}
          </p>
        </div>
      </div>

      {activeNotice && (
        <div className="gr-notice" role="note" aria-label="Non-binding research notice">
          <div className="gr-notice-head">
            <span className="gr-notice-title">
              <AlertTriangle size={14} aria-hidden="true" />
              <span>Pointers only, not legal advice</span>
            </span>
            <span className="gr-pill gr-pill-warn">
              Not checked against official law
            </span>
          </div>
          <p>{activeNotice}</p>
        </div>
      )}

      {catalogError && (
        <p className="error" role="alert">
          {catalogError}
        </p>
      )}

      {coversMatter && <form className="gr-form" onSubmit={handleSubmit}>
        <div className="gr-field">
          <span className="gr-field-label">
            <span>Places</span>
            <span className="gr-field-hint">
              {selectedJurisdictions.length === 0
                ? "Detected from your question"
                : `${selectedJurisdictions.length} selected`}
            </span>
          </span>
          <div
            className="gr-chips"
            role="group"
            aria-label="Choose places to search"
          >
            {availableJurisdictions.map((code) => {
              const pressed = selectedJurisdictions.includes(code);
              return (
                <button
                  key={code}
                  type="button"
                  className="gr-chip"
                  aria-pressed={pressed}
                  onClick={() => toggleJurisdiction(code)}
                >
                  <span>{formatJurisdictionLabel(code)}</span>
                  <span className="gr-chip-code">{code}</span>
                </button>
              );
            })}
          </div>
        </div>

        <div className="gr-field">
          <label className="gr-field-label" htmlFor={queryInputId}>
            <span>What to look for</span>
            <span className="gr-field-hint">Personal details are removed</span>
          </label>
          <textarea
            id={queryInputId}
            rows={2}
            maxLength={2000}
            value={query}
            disabled={searching}
            placeholder="For example: deadline to return a security deposit"
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>

        <div className="gr-field">
          <label className="gr-field-label" htmlFor={topicInputId}>
            <span>Topic (optional)</span>
            <span className="gr-field-hint">Narrows laws and deadlines</span>
          </label>
          <input
            id={topicInputId}
            type="text"
            maxLength={120}
            value={topic}
            disabled={searching}
            placeholder="For example: residential tenancy"
            onChange={(e) => setTopic(e.target.value)}
          />
        </div>

        <div className="gr-grounding-row">
          <label
            className={`gr-checkbox-label${!webGroundingEnabled ? " gr-checkbox-disabled" : ""}`}
            htmlFor={groundingCheckId}
          >
            <input
              id={groundingCheckId}
              type="checkbox"
              checked={webGroundingEnabled && includeWebGrounding}
              disabled={catalogLoading || !webGroundingEnabled || searching}
              onChange={(e) => setIncludeWebGrounding(e.target.checked)}
            />
            <span>Also search the web</span>
          </label>

          {catalogLoading ? (
            <span className="gr-pill gr-pill-neutral" role="status">
              Checking…
            </span>
          ) : webGroundingEnabled ? (
            <span className="gr-pill gr-pill-web-grounded">
              Available
            </span>
          ) : (
            <span className="gr-pill gr-pill-disabled">Not available</span>
          )}
        </div>

        {!catalogLoading && !publicAdaptersEnabled && (
          <p className="gr-subtitle" role="status">
            Public law websites can't be searched right now. Searching still
            removes personal details and shows possible deadlines from
            built-in rules.
          </p>
        )}

        <div className="gr-form-actions">
          <button
            type="submit"
            className="primary"
            disabled={searching || !query.trim()}
          >
            <Search size={15} aria-hidden="true" />
            <span>{searching ? "Searching…" : "Search"}</span>
          </button>

          {selectedJurisdictions.length > 0 && (
            <button
              type="button"
              className="link-btn"
              disabled={searching}
              onClick={() => setSelectedJurisdictions([])}
            >
              Clear places
            </button>
          )}
        </div>
      </form>}

      {searchError && (
        <p className="error" role="alert">
          {searchError}
        </p>
      )}

      {result && (
        <div className="gr-results" aria-live="polite">
          {/* Privacy & query minimization card */}
          <div className="gr-card gr-card-sunken">
            <div className="gr-section-head">
              <h4 className="gr-section-title">
                <ShieldCheck size={14} aria-hidden="true" />
                <span>What was sent</span>
              </h4>
              <span className="gr-pill gr-pill-ok">
                {formattedRedactions.length > 0
                  ? `${formattedRedactions.length} detail${formattedRedactions.length === 1 ? "" : "s"} removed`
                  : "Privacy checked"}
              </span>
            </div>

            <code className="gr-minimized-query">{result.minimized_query}</code>

            {formattedRedactions.length > 0 ? (
              <div
                className="gr-badge-row"
                aria-label="PII redactions applied before lookup"
              >
                {formattedRedactions.map((item) => (
                  <span key={item.code} className="gr-pill gr-pill-warn">
                    Stripped: {item.label}
                  </span>
                ))}
              </div>
            ) : (
              <p className="gr-subtitle">
                No personal details found; only general legal terms were sent.
              </p>
            )}
          </div>

          {/* Adapter statuses */}
          {adapterEntries.length > 0 && (
            <div className="gr-card">
              <div className="gr-section-head">
                <h4 className="gr-section-title">Sources checked</h4>
                {result.status === "disabled" && (
                  <span className="gr-pill gr-pill-disabled">
                    Switched off
                  </span>
                )}
              </div>
              <div className="gr-adapter-grid">
                {adapterEntries.map(([key, rawStatus]) => {
                  const formatted = formatAdapterStatus(rawStatus);
                  return (
                    <div key={key} className="gr-adapter-item">
                      <span>{formatAdapterKey(key)}</span>
                      <span className={`gr-pill gr-pill-${formatted.tone}`}>
                        {formatted.label}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Unconfirmed statutory deadline hints */}
          {result.deadline_hints.length > 0 && (
            <div className="gr-card">
              <div className="gr-section-head">
                <h4 className="gr-section-title">
                  <Clock size={14} aria-hidden="true" />
                  <span>Possible deadlines</span>
                </h4>
                <span className="gr-pill gr-pill-warn">
                  Check with a lawyer
                </span>
              </div>
              <ul className="gr-deadline-list">
                {result.deadline_hints.map((hint) => (
                  <li
                    key={`${hint.jurisdiction}-${hint.statute_citation}-${hint.rule_name}`}
                    className={`gr-deadline-card gr-deadline-card--${hint.severity}`}
                  >
                    <div className="gr-badge-row">
                      <span className="gr-pill gr-pill-neutral">
                        {formatJurisdictionLabel(hint.jurisdiction)}
                      </span>
                      <span
                        className={`gr-pill ${
                          hint.severity === "high"
                            ? "gr-pill-error"
                            : hint.severity === "medium"
                              ? "gr-pill-warn"
                              : "gr-pill-available"
                        }`}
                      >
                        {hint.severity.charAt(0).toUpperCase() + hint.severity.slice(1)} priority
                      </span>
                      <span className="gr-pill gr-pill-disabled">
                        Unconfirmed non-binding hint
                      </span>
                    </div>
                    <h5 className="gr-deadline-title">{hint.rule_name}</h5>
                    <div className="gr-deadline-days">
                      {formatDeadlineDays(hint.deadline_days)} ·{" "}
                      <span>{hint.statute_citation}</span>
                    </div>
                    <p className="gr-deadline-summary">{hint.summary}</p>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Provenance-tagged authority hits */}
          <div className="gr-card">
            <div className="gr-section-head">
              <h4 className="gr-section-title">
                Pointers <span className="gr-count num">{result.hits.length}</span>
              </h4>
              <div className="gr-badge-row">
                <span className="gr-pill gr-pill-public-api">
                  {provenanceLabel("public_api")}: {publicApiCount}
                </span>
                <span className="gr-pill gr-pill-web-grounded">
                  {provenanceLabel("web_grounded")}: {webGroundedCount}
                </span>
              </div>
            </div>

            {result.hits.length === 0 ? (
              <p className="gr-empty">
                {result.status === "disabled"
                  ? "Public law websites and web search can't be searched right now."
                  : "Nothing matched. Try broader words or another place."}
              </p>
            ) : (
              <ul className="gr-hit-list">
                {result.hits.map((hit, idx) => (
                  <AuthorityHitCard
                    key={`${hit.provenance}-${hit.citation}-${hit.url}-${idx}`}
                    hit={hit}
                  />
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
