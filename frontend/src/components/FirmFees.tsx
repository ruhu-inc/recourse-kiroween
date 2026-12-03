// The firm's confirmed fees in the agent builder: an amount, a currency (NGN
// unless changed) and an optional label, up to five. Saving proposes the whole
// list as a change the owner then confirms, like any other part of the draft.
// A reply may quote these fees exactly; any other amount is held for review.
import { useState } from "react";
import { titleCase } from "../lib/titleCase";
import type { FirmFee } from "../lib/api";

export const MAX_FEES = 5;
const AMOUNT = /^\d{1,12}(\.\d{1,2})?$/;
const CURRENCY = /^[A-Za-z]{3}$/;

export function parseFees(raw: string | null | undefined): FirmFee[] {
  if (!raw) return [];
  try {
    const items: unknown = JSON.parse(raw);
    return Array.isArray(items)
      ? items.filter((f): f is FirmFee => !!f && typeof f === "object" && typeof (f as FirmFee).amount === "string"
        && typeof (f as FirmFee).currency === "string")
      : [];
  } catch { return []; }
}

export function formatMoney(amount: string, currency: string): string {
  const value = Number(amount);
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency, minimumFractionDigits: 0, maximumFractionDigits: 2 })
      .format(value);
  } catch { return `${currency} ${amount}`; }
}

// "First consultation · ₦25,000; Contract review · ₦50,000", or null when none.
export function formatFees(raw: string | null | undefined): string | null {
  const fees = parseFees(raw);
  if (!fees.length) return null;
  return fees.map((f) => f.label ? `${f.label} · ${formatMoney(f.amount, f.currency)}` : formatMoney(f.amount, f.currency))
    .join("; ");
}

interface Row { amount: string; currency: string; label: string }
const blank = (): Row => ({ amount: "", currency: "NGN", label: "" });

// Rows the owner typed, checked and turned into fees; a message names the first problem.
export function feesFromRows(rows: Row[]): { fees: FirmFee[] } | { problem: string } {
  const fees: FirmFee[] = [];
  for (const row of rows) {
    const amount = row.amount.replace(/[,\s]/g, "");
    if (!amount && !row.label.trim()) continue;
    if (!AMOUNT.test(amount) || Number(amount) <= 0) return { problem: "Enter each amount as a number, such as 25000." };
    const currency = (row.currency.trim() || "NGN").toUpperCase();
    if (!CURRENCY.test(currency)) return { problem: "Use a three-letter currency code, such as NGN." };
    fees.push({ amount, currency, ...(row.label.trim() ? { label: row.label.trim() } : {}) });
  }
  return fees.length > MAX_FEES ? { problem: `Set at most ${MAX_FEES} fees.` } : { fees };
}

export function FeesEditor({ value, busy, onPropose }: {
  value: string | null | undefined; busy: boolean; onPropose: (fees: FirmFee[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState<Row[]>([]);
  const [problem, setProblem] = useState("");
  function start() {
    const current = parseFees(value).map((f) => ({ amount: f.amount, currency: f.currency, label: f.label ?? "" }));
    setRows(current.length ? current : [blank()]); setProblem(""); setOpen(true);
  }
  function set(i: number, patch: Partial<Row>) {
    setRows((current) => current.map((row, at) => at === i ? { ...row, ...patch } : row));
  }
  if (!open) {
    return <button type="button" className="link-btn" disabled={busy} onClick={start}>
      {titleCase(parseFees(value).length ? "Change fees" : "Add fees")}
    </button>;
  }
  return <form className="fees-editor" aria-label="Fees" onSubmit={(e) => {
    e.preventDefault();
    const checked = feesFromRows(rows);
    if ("problem" in checked) { setProblem(checked.problem); return; }
    onPropose(checked.fees); setOpen(false);
  }}>
    <p className="muted small">Your agent may quote these fees exactly. Any other amount goes to a lawyer first.</p>
    {rows.map((row, i) => <fieldset key={i} className="fee-row" disabled={busy}>
      <legend className="sr-only">{`Fee ${i + 1}`}</legend>
      <label className="field-label">{titleCase("What it's for")}
        <input value={row.label} maxLength={80} placeholder="First consultation" onChange={(e) => set(i, { label: e.target.value })} />
      </label>
      <label className="field-label">{titleCase("Amount")}
        <input value={row.amount} inputMode="decimal" maxLength={18} placeholder="25,000" onChange={(e) => set(i, { amount: e.target.value })} />
      </label>
      <label className="field-label">{titleCase("Currency")}
        <input value={row.currency} maxLength={3} autoCapitalize="characters" onChange={(e) => set(i, { currency: e.target.value })} />
      </label>
      <button type="button" className="link-btn" onClick={() => setRows((current) => current.filter((_, at) => at !== i))}>
        {titleCase("Remove")}
      </button>
    </fieldset>)}
    {rows.length < MAX_FEES && <button type="button" className="link-btn" disabled={busy}
      onClick={() => setRows((current) => [...current, blank()])}>{titleCase("Add another fee")}</button>}
    {problem && <p className="error" role="alert">{problem}</p>}
    <div className="builder-actions">
      <button className="secondary" disabled={busy}>{titleCase("Propose fees")}</button>
      <button type="button" className="link-btn" disabled={busy} onClick={() => setOpen(false)}>{titleCase("Cancel")}</button>
    </div>
  </form>;
}
