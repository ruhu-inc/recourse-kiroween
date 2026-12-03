// Which public law websites cover a matter's place. The public sources
// (EUR-Lex, eCFR, CourtListener, legislation.gov.uk) cover only the EU, the US
// and the UK, so on a matter elsewhere (Nigeria, say) none of them is offered
// (manual test I2). The matter's jurisdiction is free text, such as "England"
// or "Lagos State, Nigeria"; a code such as "US-CA" is accepted too.

const UK = ["united kingdom", "uk", "great britain", "britain", "england", "wales", "scotland",
  "northern ireland", "england and wales"];
const EU = ["european union", "eu", "austria", "belgium", "bulgaria", "croatia", "cyprus", "czechia",
  "czech republic", "denmark", "estonia", "finland", "france", "germany", "greece", "hungary", "ireland",
  "republic of ireland", "italy", "latvia", "lithuania", "luxembourg", "malta", "netherlands", "poland",
  "portugal", "romania", "slovakia", "slovenia", "spain", "sweden"];
const US = ["united states", "united states of america", "usa", "us", "america"];

function words(value: string): string {
  return value.toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9-]+/g, " ").trim();
}

/** Public-source jurisdiction codes for a matter's place, limited to `available`; [] when none cover it. */
export function publicSourceCodesFor(jurisdiction: string | null | undefined,
  available: readonly string[] = ["EU", "US-FED", "US-CA", "US-NY", "UK"]): string[] {
  if (!jurisdiction?.trim()) return [];
  const code = jurisdiction.trim().toUpperCase();
  if (available.includes(code)) return [code];
  const place = words(jurisdiction);
  // The last part names the country: "Lagos State, Nigeria", "Austin, Texas, United States".
  const parts = jurisdiction.split(",").map(words).filter(Boolean);
  const has = (names: string[]) => names.includes(place) || parts.some((p) => names.includes(p));
  let codes: string[] = [];
  if (has(UK)) codes = ["UK"];
  else if (has(EU)) codes = ["EU"];
  else if (has(US) || has(["california", "new york", "new york state"])) {
    codes = ["US-FED"];
    if (has(["california"])) codes.push("US-CA");
    if (has(["new york", "new york state"])) codes.push("US-NY");
  }
  return codes.filter((c) => available.includes(c));
}
