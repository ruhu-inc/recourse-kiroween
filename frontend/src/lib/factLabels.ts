// Readable names for fact keys. Keys are stored as snake_case identifiers
// ("tenancy_end_date"); people should read "Tenancy end date". Known keys can
// get a hand-written label here; anything else is derived from the key.
const LABELS: Record<string, string> = {
  dob: "Date of birth",
  id_number: "ID number",
};

export function factLabel(key: string): string {
  if (LABELS[key]) return LABELS[key];
  const words = key.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : key;
}
