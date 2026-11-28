// Groups for the summary at the end of a fact check: the details someone
// answered, sorted under People, Dates, Place and Money so they can be read
// at a glance. Keys are free-form snake_case, so this matches on words in the
// key; anything unmatched goes under "Other Details".
export type FactGroup = "people" | "dates" | "place" | "money" | "other";

export const FACT_GROUP_ORDER: readonly FactGroup[] = ["people", "dates", "place", "money", "other"];

export const FACT_GROUP_LABELS: Record<FactGroup, string> = {
  people: "People",
  dates: "Dates",
  place: "Place",
  money: "Money",
  other: "Other Details",
};

// Checked in this order, so "deposit_paid_date" is a date and
// "landlord_address" is a place.
const RULES: readonly [FactGroup, RegExp][] = [
  ["dates", /(^|_)(date|dates|dob|day|deadline|when|on|since|until|started|ended|year|month)(_|$)|_date$|_at$/],
  ["money", /(^|_)(amount|deposit|rent|price|cost|costs|fee|fees|money|salary|wage|wages|pay|paid|owed|sum|value|refund|compensation|damages)(_|$)/],
  ["place", /(^|_)(jurisdiction|address|location|country|city|state|county|region|postcode|zip|property|premises|place|where)(_|$)/],
  ["people", /(^|_)(name|names|landlord|tenant|employer|employee|party|parties|person|people|seller|buyer|company|business|client|spouse|partner|child|children|witness|agent|contact|role)(_|$)/],
];

export function factGroup(key: string): FactGroup {
  const k = key.toLowerCase();
  for (const [group, rule] of RULES) if (rule.test(k)) return group;
  return "other";
}

// Items grouped in display order; empty groups are left out.
export function groupFacts<T>(items: readonly T[], keyOf: (item: T) => string): { group: FactGroup; items: T[] }[] {
  const buckets = new Map<FactGroup, T[]>();
  for (const item of items) {
    const g = factGroup(keyOf(item));
    buckets.set(g, [...(buckets.get(g) ?? []), item]);
  }
  return FACT_GROUP_ORDER.filter((g) => buckets.has(g)).map((g) => ({ group: g, items: buckets.get(g)! }));
}
