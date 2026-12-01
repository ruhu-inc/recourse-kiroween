// Choosing a handle (docs/14 section 9). The format is checked as you type;
// availability 300 ms after the last keystroke, cancelling anything no longer
// needed and ignoring answers that arrive late. If the check itself fails it
// says so and leaves the decision to the server when saving: it never guesses.
import { useEffect, useId, useRef, useState } from "react";
import { Check, Globe, Loader2, X } from "lucide-react";
import { api, type HandleCheck } from "../lib/api";
import { handleFormatHint, normalizeHandle } from "../lib/handles";

export type HandleStatus = "idle" | "checking" | "available" | "unavailable" | "unknown";

export function HandleField({ value, onChange, profileId, organisationId, account, label = "Handle", current, onStatus, purpose }: {
  value: string;
  onChange: (value: string) => void;
  profileId?: string | null;
  // Checking a firm's own handle rather than an agent's (Requirement 34.10).
  organisationId?: string | null;
  // Checking the person's own handle (identity Requirement 22.9).
  account?: boolean;
  label?: string;
  // The agent's (or firm's) handle now: shown as available without asking.
  current?: string | null;
  onStatus?: (status: HandleStatus) => void;
  // What the handle is for, shown until there is a result to show.
  purpose?: string;
}) {
  const id = useId();
  const [result, setResult] = useState<HandleCheck | null>(null);
  const [status, setStatus] = useState<HandleStatus>("idle");
  const seq = useRef(0);
  const handle = normalizeHandle(value);
  const hint = value ? handleFormatHint(value) : null;

  useEffect(() => { onStatus?.(status); }, [status, onStatus]);

  useEffect(() => {
    const mine = ++seq.current;
    setResult(null);
    if (!handle || hint) { setStatus(hint ? "unavailable" : "idle"); return; }
    if (current && handle === current) { setStatus("available"); return; }
    setStatus("checking");
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api.checkHandle(handle, profileId, controller.signal, organisationId, account)
        .then((r) => { if (mine === seq.current) { setResult(r); setStatus(r.available ? "available" : "unavailable"); } })
        .catch((e) => { if (mine === seq.current && (e as Error).name !== "AbortError") setStatus("unknown"); });
    }, 300);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [handle, hint, profileId, organisationId, account, current]);

  const yours = account ? "This is your handle now."
    : organisationId ? "This is your firm's handle." : "This is your agent's handle.";
  const message = hint
    ?? (status === "checking" ? "Checking…"
      : status === "available" ? (current && handle === current ? yours : `@${handle} is available.`)
      : status === "unknown" ? "Couldn't check right now. We'll check again when you save."
      : result?.message ?? "");
  return (
    <div className="handle-field">
      <label className="field-label" htmlFor={id}>{label}</label>
      <div className={`handle-input handle-${status}`}>
        <span className="handle-at" aria-hidden="true">@</span>
        <input id={id} value={value} maxLength={40} autoCapitalize="none" autoCorrect="off" spellCheck={false}
          aria-describedby={`${id}-status`} aria-invalid={status === "unavailable" || undefined}
          onChange={(e) => onChange(e.target.value.replace(/\s/g, "").toLowerCase())} />
        <span className="handle-icon" aria-hidden="true">
          {status === "checking" && <Loader2 size={16} className="spin" />}
          {status === "available" && <Check size={16} />}
          {status === "unavailable" && <X size={16} />}
        </span>
      </div>
      <p id={`${id}-status`} className={`handle-status handle-status-${status}`} role="status" aria-live="polite">
        {message || (purpose ?? "Letters, numbers and single hyphens. People use it to find and recognise your agent.")}
      </p>
      {result && !result.available && result.suggestions.length > 0 && (
        <div className="handle-suggestions" role="group" aria-label="Available alternatives">
          <span className="small muted">Try</span>
          {result.suggestions.map((s) => (
            <button key={s} type="button" className="chip" onClick={() => onChange(s)}>@{s}</button>
          ))}
        </div>
      )}
    </div>
  );
}

// The handle beside a display name everywhere an agent appears.
export function AgentHandle({ handle }: { handle?: string | null }) {
  if (!handle) return null;
  return <span className="agent-handle">@{handle}</span>;
}

// The agent's firm handle and the domains the firm has shown it controls,
// beside the agent's own handle. Plain text, never the Verified badge: a
// domain proves the website, not the lawyer (Requirement 37.9).
export function AgentDomains({ domains, firmHandle }: { domains?: string[]; firmHandle?: string | null }) {
  if (!domains?.length && !firmHandle) return null;
  return <span className="agent-domains">
    {firmHandle && <span className="agent-firm-handle">part of @{firmHandle}</span>}
    {domains?.map((d) => <span key={d} className="agent-domain" title={`The firm has shown it controls ${d}`}>
      <Globe size={12} aria-hidden="true" /><span className="sr-only">Firm website: </span>{d}
    </span>)}
  </span>;
}
