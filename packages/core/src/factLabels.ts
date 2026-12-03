// Readable names for fact keys. Keys are stored as snake_case identifiers
// ("tenancy_end_date"); people should read "Tenancy end date". Known keys get
// a plain, hand-written label here ("counterparty" is "The other side");
// anything else is derived from the key.
const LABELS: Record<string, string> = {
  dob: "Date of birth",
  id_number: "ID number",
  counterparty: "The other side",
  contract_type: "Type of agreement",
  amount: "Amount",
  deadline: "Deadline",
  signed_date: "Date signed",
  dispute: "What the disagreement is about",
  desired_outcome: "What you want to happen",
  notice_given: "Notice given",
  breach: "What went wrong",
};

export function factLabel(key: string): string {
  if (LABELS[key]) return LABELS[key];
  const words = key.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : key;
}

// A fact's value as people should read it: sentence case ("landlord" is
// "Landlord", "flat rental" is "Flat rental"), and a stray code-style value
// ("human_required") in words. Anything already capitalised is left alone, so
// names, amounts and places read exactly as written.
export function factValue(value: string): string {
  let text = value.trim();
  if (/^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$/.test(text)) text = text.replace(/_/g, " ");
  return /^[a-z](?![A-Z])/.test(text) ? text.charAt(0).toUpperCase() + text.slice(1) : text;
}
