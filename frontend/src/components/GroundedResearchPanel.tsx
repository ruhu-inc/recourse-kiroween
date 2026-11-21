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

function normalizeDefaultJurisdiction(
  value: string | null | undefined,
  available: readonly string[],
): string[] {
  if (!value) return [];
  const norm = value.trim().toUpperCase();
  if (!norm) return [];
  return available.includes(norm) ? [norm] : [];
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
        <span>Source: {hit.source_api}</span>
        {hit.published_date && <span>Published: {hit.published_date}</span>}
        {!safeHref && <span>External link omitted (unsupported URL)</span>}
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
    () =>
      normalizeDefaultJurisdiction(
        defaultJurisdiction,
        SUPPORTED_JURISDICTION_CODES,
      ),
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
          const initial = normalizeDefaultJurisdiction(
            defaultJurisdiction,
            available,
          );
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

  const availableJurisdictions: readonly string[] =
    catalog && catalog.jurisdictions.length > 0
      ? catalog.jurisdictions
      : SUPPORTED_JURISDICTION_CODES;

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
        err instanceof Error ? err.message : "Grounded research request failed.",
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
      aria-label="EU and US grounded legal research"
    >
      <div className="gr-header">
        <div className="gr-title-wrap">
          <h3 className="gr-title">
            <Globe size={16} aria-hidden="true" />
            <span>EU &amp; US Grounded Research</span>
          </h3>
          <p className="gr-subtitle">
            Search public statutory and case-law APIs (EUR-Lex, eCFR,
            CourtListener, legislation.gov.uk) and optional web grounding.
            Private names and matter identifiers are stripped before any
            external lookup.
          </p>
        </div>
      </div>

      {activeNotice && (
        <div className="gr-notice" role="note" aria-label="Non-binding research notice">
          <div className="gr-notice-head">
            <span className="gr-notice-title">
              <AlertTriangle size={14} aria-hidden="true" />
              <span>Non-binding research only</span>
            </span>
            <span className="gr-pill gr-pill-warn">
              Not verified official corpus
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

      <form className="gr-form" onSubmit={handleSubmit}>
        <div className="gr-field">
          <span className="gr-field-label">
            <span>Jurisdictions</span>
            <span className="gr-field-hint">
              {selectedJurisdictions.length === 0
                ? "Auto-detect from query"
                : `${selectedJurisdictions.length} selected`}
            </span>
          </span>
          <div
            className="gr-chips"
            role="group"
            aria-label="Select research jurisdictions"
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
            <span>Legal issue or statutory query</span>
            <span className="gr-field-hint">PII automatically minimized</span>
          </label>
          <textarea
            id={queryInputId}
            rows={2}
            maxLength={2000}
            value={query}
            disabled={searching}
            placeholder="e.g., California security deposit 21 day return deadline or GDPR Article 17 erasure"
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>

        <div className="gr-field">
          <label className="gr-field-label" htmlFor={topicInputId}>
            <span>Topic (optional)</span>
            <span className="gr-field-hint">Narrow statutes &amp; deadlines</span>
          </label>
          <input
            id={topicInputId}
            type="text"
            maxLength={120}
            value={topic}
            disabled={searching}
            placeholder="e.g., residential tenancy, employment wages, consumer rights"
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
            <span>Google Search Grounding (web retrieval)</span>
          </label>

          {catalogLoading ? (
            <span className="gr-pill gr-pill-neutral" role="status">
              Checking server capabilities…
            </span>
          ) : webGroundingEnabled ? (
            <span className="gr-pill gr-pill-web-grounded">
              Enabled on server
            </span>
          ) : (
            <span className="gr-pill gr-pill-disabled">Disabled on server</span>
          )}
        </div>

        {!catalogLoading && !publicAdaptersEnabled && (
          <p className="gr-subtitle" role="status">
            Public legal API adapters are currently disabled on this server.
            Submitting will still minimize your query and surface local
            non-binding statutory deadline hints.
          </p>
        )}

        <div className="gr-form-actions">
          <button
            type="submit"
            className="primary"
            disabled={searching || !query.trim()}
          >
            <Search size={15} aria-hidden="true" />
            <span>{searching ? "Searching…" : "Run grounded research"}</span>
          </button>

          {selectedJurisdictions.length > 0 && (
            <button
              type="button"
              className="link-btn"
              disabled={searching}
              onClick={() => setSelectedJurisdictions([])}
            >
              Clear jurisdictions
            </button>
          )}
        </div>
      </form>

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
                <span>Minimized outbound query</span>
              </h4>
              <span className="gr-pill gr-pill-ok">
                {formattedRedactions.length > 0
                  ? `${formattedRedactions.length} PII redaction${formattedRedactions.length === 1 ? "" : "s"}`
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
                No private identifiers detected; only generic legal terms were
                used.
              </p>
            )}
          </div>

          {/* Adapter statuses */}
          {adapterEntries.length > 0 && (
            <div className="gr-card">
              <div className="gr-section-head">
                <h4 className="gr-section-title">Adapter statuses</h4>
                {result.status === "disabled" && (
                  <span className="gr-pill gr-pill-disabled">
                    External adapters disabled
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
                  <span>Unconfirmed deadline hints</span>
                </h4>
                <span className="gr-pill gr-pill-warn">
                  Non-binding · verify with counsel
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
                        {hint.severity} priority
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
                Authority pointers ({result.hits.length})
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
                  ? "External public legal APIs and web grounding are disabled on this server."
                  : "No matching authority pointers returned for this minimized query. Try broadening the legal terms or selecting another jurisdiction."}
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
