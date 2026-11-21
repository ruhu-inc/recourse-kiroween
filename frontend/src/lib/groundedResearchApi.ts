import { req } from "./api";

export type ProvenanceClass = "open_alvary_official" | "public_api" | "web_grounded";

export interface ProvenanceClassInfo {
  code: ProvenanceClass | string;
  description: string;
  verified_official_corpus: string;
}

export interface AdapterMetadata {
  jurisdiction_code: string;
  country: string;
  display_name: string;
  languages: string[];
  provenance: ProvenanceClass;
  source_api: string;
  verification_authority: string;
  deadline_rules: string[];
  enabled: boolean;
  configured: boolean;
}

export interface JurisdictionsCatalogResponse {
  jurisdictions: string[];
  public_api_jurisdictions: string[];
  grounded_jurisdictions: string[];
  eu_us_legal_adapters_enabled: boolean;
  web_grounding_enabled: boolean;
  provenance_classes: ProvenanceClassInfo[];
  adapters: AdapterMetadata[];
  non_binding_notice: string;
}

export interface GroundedResearchRequest {
  query: string;
  jurisdictions?: string[] | null;
  topic?: string | null;
  include_web_grounding?: boolean;
  limit?: number;
}

export interface AuthorityHit {
  source_api: string;
  jurisdiction: string;
  title: string;
  citation: string;
  url: string;
  snippet: string;
  provenance: ProvenanceClass;
  published_date: string | null;
  eli_uri: string | null;
  verified_official_corpus: boolean;
}

export interface DeadlineHint {
  jurisdiction: string;
  rule_name: string;
  deadline_days: number;
  summary: string;
  severity: "high" | "medium" | "info";
  statute_citation: string;
  non_binding: boolean;
}

export interface GroundedResearchResponse {
  matter_id: string;
  status: "completed" | "disabled";
  minimized_query: string;
  redactions: string[];
  jurisdictions: string[];
  hits: AuthorityHit[];
  deadline_hints: DeadlineHint[];
  provenance_summary: Record<string, number>;
  adapter_statuses: Record<string, string>;
  eu_us_legal_adapters_enabled: boolean;
  web_grounding_enabled: boolean;
  verified_official_corpus: false;
  non_binding_notice: string;
}

export const SUPPORTED_JURISDICTION_CODES = [
  "EU",
  "US-FED",
  "US-CA",
  "US-NY",
  "UK",
] as const;

export type ProvenanceTone = "official" | "public-api" | "web-grounded" | "neutral";

export type AdapterStatusTone = "ok" | "available" | "disabled" | "warn" | "error";

export interface FormattedAdapterStatus {
  label: string;
  tone: AdapterStatusTone;
}

export interface FormattedRedaction {
  code: string;
  label: string;
}

const PROVENANCE_LABELS: Record<string, string> = {
  public_api: "Public API",
  web_grounded: "Web grounded",
  open_alvary_official: "Official corpus",
};

const JURISDICTION_LABELS: Record<string, string> = {
  EU: "EU",
  "US-FED": "US Federal",
  "US-CA": "US · California",
  "US-NY": "US · New York",
  UK: "UK",
};

const REDACTION_LABELS: Record<string, string> = {
  private_fact: "Private matter fact",
  email: "Email address",
  url: "URL",
  iban: "IBAN / bank account",
  phone_or_id: "Phone or ID number",
  case_or_account_id: "Case or account ID",
  address: "Street address",
  currency_amount: "Monetary amount",
  party_entity: "Organization name",
  party_name: "Party name",
  narrative_phrase: "Personal narrative",
  narrative_truncated: "Long narrative condensed",
  fallback_to_topic: "Fell back to generic topic",
};

const ADAPTER_STATUS_MAP: Record<string, FormattedAdapterStatus> = {
  ok: { label: "Active", tone: "ok" },
  available: { label: "Available", tone: "available" },
  disabled: { label: "Disabled", tone: "disabled" },
  grounding_disabled: { label: "Grounding off", tone: "disabled" },
  unconfigured: { label: "Not configured", tone: "warn" },
  error: { label: "Unavailable", tone: "error" },
};

// Reject ASCII control chars (0x00-0x1F, 0x7F) anywhere in an external URL.
const CONTROL_CHAR_RE = /[\u0000-\u001F\u007F]/;

function humanizeCode(code: string): string {
  const cleaned = code.replace(/[_-]+/g, " ").trim();
  if (!cleaned) return "";
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
}

/**
 * Human-readable provenance label. Strictly distinguishes official verified
 * corpus from non-binding public APIs and web search grounding.
 */
export function provenanceLabel(provenance: string): string {
  const key = provenance.trim();
  if (PROVENANCE_LABELS[key]) return PROVENANCE_LABELS[key];
  return humanizeCode(key) || "External source";
}

export function provenanceTone(provenance: string): ProvenanceTone {
  switch (provenance.trim()) {
    case "open_alvary_official":
      return "official";
    case "public_api":
      return "public-api";
    case "web_grounded":
      return "web-grounded";
    default:
      return "neutral";
  }
}

/**
 * Structural provenance check: only `open_alvary_official` hits explicitly
 * verified by the server can ever count as verified official corpus.
 * `public_api` and `web_grounded` hits ALWAYS return `false`.
 */
export function isVerifiedOfficialCorpus(
  hit: Pick<AuthorityHit, "provenance" | "verified_official_corpus">,
): boolean {
  return (
    hit.provenance === "open_alvary_official" &&
    hit.verified_official_corpus === true
  );
}

export function separateHitsByProvenance(hits: readonly AuthorityHit[]): {
  official: AuthorityHit[];
  publicApi: AuthorityHit[];
  webGrounded: AuthorityHit[];
} {
  const official: AuthorityHit[] = [];
  const publicApi: AuthorityHit[] = [];
  const webGrounded: AuthorityHit[] = [];
  for (const hit of hits) {
    if (isVerifiedOfficialCorpus(hit)) {
      official.push(hit);
    } else if (hit.provenance === "public_api") {
      publicApi.push(hit);
    } else if (hit.provenance === "web_grounded") {
      webGrounded.push(hit);
    }
  }
  return { official, publicApi, webGrounded };
}

/**
 * Validates an external link for safe rendering in `<a href>`.
 * Allows only `https://` and `http://` URLs with a valid hostname and no
 * embedded credentials or control characters. Rejects `javascript:`, `data:`,
 * `vbscript:`, `file:`, relative paths, and malformed inputs.
 */
export function safeExternalUrl(raw: string | null | undefined): string | null {
  if (typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!trimmed || CONTROL_CHAR_RE.test(trimmed)) return null;
  if (!/^https?:\/\//i.test(trimmed)) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return null;
    if (!parsed.hostname) return null;
    if (parsed.username || parsed.password) return null;
    return parsed.href;
  } catch {
    return null;
  }
}

export function formatAdapterStatus(status: string): FormattedAdapterStatus {
  const key = status.trim().toLowerCase();
  if (ADAPTER_STATUS_MAP[key]) return ADAPTER_STATUS_MAP[key];
  return { label: humanizeCode(key) || "Unknown", tone: "disabled" };
}

export function formatAdapterKey(key: string): string {
  const trimmed = key.trim();
  if (trimmed === "google_search_grounding") return "Google Search Grounding";
  if (trimmed.startsWith("google_search_grounding:")) {
    const code = trimmed.slice("google_search_grounding:".length).trim();
    return code ? `Web Grounding (${code})` : "Google Search Grounding";
  }
  return JURISDICTION_LABELS[trimmed] ?? trimmed;
}

export function formatJurisdictionLabel(code: string): string {
  const norm = code.trim().toUpperCase();
  return JURISDICTION_LABELS[norm] ?? norm;
}

export function formatRedactionCode(code: string): string {
  const key = code.trim().toLowerCase();
  if (REDACTION_LABELS[key]) return REDACTION_LABELS[key];
  return humanizeCode(key) || "Redacted item";
}

export function formatRedactions(codes: readonly string[]): FormattedRedaction[] {
  const seen = new Set<string>();
  const out: FormattedRedaction[] = [];
  for (const raw of codes) {
    const code = raw.trim();
    if (!code || seen.has(code)) continue;
    seen.add(code);
    out.push({ code, label: formatRedactionCode(code) });
  }
  return out;
}

export function formatDeadlineDays(days: number): string {
  if (!Number.isFinite(days) || days <= 0) return "Verify deadline";
  if (days === 1) return "1 day";
  if (days >= 365 && days % 365 === 0) {
    const years = days / 365;
    return `${years} ${years === 1 ? "year" : "years"} (${days.toLocaleString("en-US")} days)`;
  }
  return `${days.toLocaleString("en-US")} days`;
}

export function getJurisdictionsCatalog(
  signal?: AbortSignal,
): Promise<JurisdictionsCatalogResponse> {
  return req<JurisdictionsCatalogResponse>(
    "GET",
    "/v1/research/jurisdictions",
    undefined,
    undefined,
    signal,
  );
}

export function runGroundedResearch(
  matterId: string,
  body: GroundedResearchRequest,
  signal?: AbortSignal,
): Promise<GroundedResearchResponse> {
  const cleanJurisdictions = body.jurisdictions
    ?.map((j) => j.trim().toUpperCase())
    .filter(Boolean)
    .slice(0, 5);
  const cleanTopic = body.topic?.trim() || null;
  const limit =
    typeof body.limit === "number" && Number.isFinite(body.limit)
      ? Math.max(1, Math.min(10, Math.round(body.limit)))
      : 4;

  const payload: GroundedResearchRequest = {
    query: body.query.trim(),
    jurisdictions:
      cleanJurisdictions && cleanJurisdictions.length > 0
        ? cleanJurisdictions
        : null,
    topic: cleanTopic,
    include_web_grounding: Boolean(body.include_web_grounding),
    limit,
  };

  return req<GroundedResearchResponse>(
    "POST",
    `/v1/matters/${encodeURIComponent(matterId)}/research/grounded`,
    payload,
    undefined,
    signal,
  );
}
