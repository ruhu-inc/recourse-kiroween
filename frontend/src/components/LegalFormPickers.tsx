// Form fields for the legal agent consoles that let people choose things by
// name instead of typing raw IDs or amounts in cents. Each picker falls back
// to a plain text field when the list is not available, and keeps the raw ID
// under "Technical details" for audit.
import { useId, useState, type ReactNode } from "react";
import type { Profile } from "../lib/api";
import { formatWorkOrderStateLabel, getTaskTypeLabel, type LegalWorkOrder } from "../lib/legalAgentsApi";
import { formatMinorAmount, parseMajorAmountToMinor } from "../lib/legalAgentsPhasesApi";
import { referableMatterLabel, type ReferableMatter } from "../lib/referralsApi";

const OTHER = "__other__";

function TechId({ label, value }: { label: string; value: string }) {
  if (!value.trim()) return null;
  return (
    <details className="tech-details">
      <summary>Technical details</summary>
      <dl>
        <dt>{label}</dt>
        <dd>{value}</dd>
      </dl>
    </details>
  );
}

function fieldClass(full?: boolean): string {
  return full ? "ux-legal-field ux-legal-field--full" : "ux-legal-field";
}

export function profileOptionLabel(profile: Profile): string {
  const notes: string[] = [];
  if (!profile.verified) notes.push("not verified yet");
  if (profile.publication_state && profile.publication_state !== "published") {
    notes.push(profile.publication_state.replaceAll("_", " "));
  }
  const handle = profile.handle ? ` (@${profile.handle})` : "";
  return `${profile.display_name}${handle}${notes.length ? ` — ${notes.join(", ")}` : ""}`;
}

/** Choose one of the practice's own agent profiles; the value is the profile ID. */
export function ProfileField({
  label = "Agent profile",
  value,
  onChange,
  profiles,
  required,
  full,
  hint,
}: {
  label?: string;
  value: string;
  onChange: (profileId: string) => void;
  profiles: Profile[];
  required?: boolean;
  full?: boolean;
  hint?: ReactNode;
}) {
  const id = useId();
  const hintId = `${id}-hint`;
  const known = profiles.some((p) => p.id === value);
  if (profiles.length === 0) {
    return (
      <div className={fieldClass(full)}>
        <label htmlFor={id}>{label} ID</label>
        <input
          id={id}
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-describedby={hintId}
          autoComplete="off"
          spellCheck={false}
          required={required}
        />
        <span className="ux-legal-field-hint" id={hintId}>
          Your agent profiles could not be loaded, so they can&apos;t be listed by name. Reload
          the page to try again, or paste the profile ID if you have it.
        </span>
      </div>
    );
  }
  return (
    <div className={fieldClass(full)}>
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        value={known ? value : ""}
        onChange={(e) => onChange(e.target.value)}
        aria-describedby={hint ? hintId : undefined}
        required={required}
      >
        <option value="">Choose a profile…</option>
        {profiles.map((p) => (
          <option key={p.id} value={p.id}>
            {profileOptionLabel(p)}
          </option>
        ))}
      </select>
      {hint && (
        <span className="ux-legal-field-hint" id={hintId}>
          {hint}
        </span>
      )}
      <TechId label="Profile ID" value={known ? value : ""} />
    </div>
  );
}

/**
 * Choose a matter the practice already knows about (from referable matters),
 * or enter its ID. Professionals cannot list a client's matters otherwise.
 */
export function MatterField({
  value,
  onChange,
  matters,
  required,
  full,
}: {
  value: string;
  onChange: (matterId: string) => void;
  matters: ReferableMatter[] | null;
  required?: boolean;
  full?: boolean;
}) {
  const id = useId();
  const textId = `${id}-text`;
  const hintId = `${id}-hint`;
  const list = matters ?? [];
  const known = list.some((m) => m.matter_id === value);
  const [typing, setTyping] = useState(() => list.length === 0 || (value.trim() !== "" && !known));
  const showText = list.length === 0 || typing;
  const typedHint = "Copy it from the matter's Technical details in your Inbox or Billing.";

  if (list.length === 0) {
    return (
      <div className={fieldClass(full)}>
        <label htmlFor={textId}>Matter ID</label>
        <input
          id={textId}
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-describedby={hintId}
          autoComplete="off"
          spellCheck={false}
          required={required}
        />
        <span className="ux-legal-field-hint" id={hintId}>
          {typedHint}
        </span>
      </div>
    );
  }
  return (
    <div className={fieldClass(full)}>
      <label htmlFor={id}>Matter</label>
      <select
        id={id}
        value={showText ? OTHER : known ? value : ""}
        aria-describedby={hintId}
        required={required && !showText}
        onChange={(e) => {
          if (e.target.value === OTHER) {
            setTyping(true);
            onChange("");
          } else {
            setTyping(false);
            onChange(e.target.value);
          }
        }}
      >
        <option value="">Choose a matter…</option>
        {list.map((m) => (
          <option key={m.matter_id} value={m.matter_id}>
            {referableMatterLabel(m)}
          </option>
        ))}
        <option value={OTHER}>Another matter (enter its ID)</option>
      </select>
      {showText && (
        <input
          id={textId}
          type="text"
          aria-label="Matter ID"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-describedby={hintId}
          autoComplete="off"
          spellCheck={false}
          required={required}
        />
      )}
      <span className="ux-legal-field-hint" id={hintId}>
        {showText
          ? typedHint
          : "Matters a client contacted your practice about, or that were referred to you."}
      </span>
      {!showText && <TechId label="Matter ID" value={known ? value : ""} />}
    </div>
  );
}

export function workOrderOptionLabel(order: LegalWorkOrder): string {
  const parts = [getTaskTypeLabel(order.task_type)];
  if (order.represented_party) parts.push(`for ${order.represented_party}`);
  parts.push(formatWorkOrderStateLabel(order.state));
  return parts.join(" · ");
}

/** Choose one of the work orders already loaded on the page, or enter its ID. */
export function WorkOrderField({
  label = "Work order",
  value,
  onChange,
  workOrders,
  required,
  full,
  noneLabel,
  showOptional = true,
}: {
  label?: string;
  value: string;
  onChange: (workOrderId: string) => void;
  workOrders: LegalWorkOrder[] | null;
  required?: boolean;
  full?: boolean;
  /** Text for the empty choice, e.g. "Not linked to a work order". */
  noneLabel?: string;
  /** Add "(optional)" to the label when the field is not required. */
  showOptional?: boolean;
}) {
  const id = useId();
  const textId = `${id}-text`;
  const hintId = `${id}-hint`;
  const list = workOrders ?? [];
  const known = list.some((o) => o.id === value);
  const [typing, setTyping] = useState(() => value.trim() !== "" && !known);
  const showText = list.length === 0 || typing;
  const optional = !required && showOptional ? " (optional)" : "";
  const typedHint =
    "Copy it from the work order's Technical details, under Agents and work orders.";

  if (list.length === 0) {
    return (
      <div className={fieldClass(full)}>
        <label htmlFor={textId}>
          Work order ID{optional}
        </label>
        <input
          id={textId}
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-describedby={hintId}
          autoComplete="off"
          spellCheck={false}
          required={required}
        />
        <span className="ux-legal-field-hint" id={hintId}>
          {typedHint}
        </span>
      </div>
    );
  }
  return (
    <div className={fieldClass(full)}>
      <label htmlFor={id}>
        {label}
        {optional}
      </label>
      <select
        id={id}
        value={showText ? OTHER : known ? value : ""}
        required={required && !showText}
        aria-describedby={showText ? hintId : undefined}
        onChange={(e) => {
          if (e.target.value === OTHER) {
            setTyping(true);
            onChange("");
          } else {
            setTyping(false);
            onChange(e.target.value);
          }
        }}
      >
        <option value="">{noneLabel ?? (required ? "Choose a work order…" : "None")}</option>
        {list.map((o) => (
          <option key={o.id} value={o.id}>
            {workOrderOptionLabel(o)}
          </option>
        ))}
        <option value={OTHER}>Another work order (enter its ID)</option>
      </select>
      {showText && (
        <>
          <input
            id={textId}
            type="text"
            aria-label="Work order ID"
            value={value}
            onChange={(e) => onChange(e.target.value)}
            aria-describedby={hintId}
            autoComplete="off"
            spellCheck={false}
            required={required}
          />
          <span className="ux-legal-field-hint" id={hintId}>
            {typedHint}
          </span>
        </>
      )}
      {!showText && <TechId label="Work order ID" value={known ? value : ""} />}
    </div>
  );
}

/**
 * An amount in major units ("25.00") for an API that takes integer minor
 * units (2500). The caller converts with parseMajorAmountToMinor on submit;
 * this field shows the same check as the person types.
 */
export function MoneyField({
  label,
  value,
  onChange,
  currency,
  hint,
  full,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  currency: string;
  hint?: string;
  full?: boolean;
}) {
  const id = useId();
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  const code = (currency || "USD").trim().toUpperCase() || "USD";
  const parsed = parseMajorAmountToMinor(value, code);
  const invalid = !parsed.ok;
  const preview = parsed.ok && parsed.minor !== null ? formatMinorAmount(parsed.minor, code) : null;
  return (
    <div className={fieldClass(full)}>
      <label htmlFor={id}>
        {label} ({code})
      </label>
      <input
        id={id}
        type="text"
        inputMode="decimal"
        autoComplete="off"
        value={value}
        placeholder="0.00"
        onChange={(e) => onChange(e.target.value)}
        aria-invalid={invalid || undefined}
        aria-describedby={invalid ? `${errorId} ${hintId}` : hintId}
      />
      <span className="ux-legal-field-hint" id={hintId}>
        {preview ? `${preview}${hint ? ` · ${hint}` : ""}` : (hint ?? "Leave blank for none.")}
      </span>
      <span className="ux-legal-field-error" id={errorId} aria-live="polite">
        {parsed.ok ? "" : parsed.error}
      </span>
    </div>
  );
}
