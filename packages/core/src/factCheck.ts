// The questions asked about each detail an agent noted ("Is this right?"),
// worded the same on the web and in the mobile apps. Nothing is used or
// shared until the person confirms it.
import type { FactView } from "./api";

export type Choice = "confirm" | "reject" | "skip";

// `laterPlace` names where an unanswered detail waits: the web app keeps it
// in the Inspector, the mobile apps in the chat's Facts screen.
// `correctInCard`: the card itself takes the right detail when one is wrong
// (the web app); otherwise the person is asked to say it in a message.
export function factCheckOptions(
  fact: FactView, agentName: string, laterPlace = "in the Inspector under Facts",
  { correctInCard = false }: { correctInCard?: boolean } = {},
): { id: Choice; label: string; detail: string }[] {
  const place = fact.key === "jurisdiction";
  return [
    { id: "confirm", label: "Yes, that's right",
      detail: place ? `${agentName} will use this law for the matter.` : `${agentName} can use it for this matter.` },
    { id: "reject", label: place ? "No, that's not where this is happening" : "No, that's wrong",
      detail: correctInCard
        ? (place ? "Type where it is happening below, or leave it empty to remove this suggestion."
          : "Type the right detail below, or leave it empty to remove this suggestion.")
        : `It won't be used or shared. Tell ${agentName === "Your agent" ? "your agent" : agentName} the right detail in your message.` },
    { id: "skip", label: "Not sure yet",
      detail: `Leave it for now. It stays ${laterPlace}, and won't be asked again.` },
  ];
}

export type Answer = { fact: FactView; choice: Choice };

export const ANSWER_TEXT: Record<Choice, string> = {
  confirm: "Confirmed",
  reject: "Marked wrong, not used",
  skip: "Left for later",
};

export function factCheckTitle(fact: Pick<FactView, "key">): string {
  return fact.key === "jurisdiction" ? "Is this where it's happening?" : "Is this right?";
}

// Where the law differs by state, the state matters, not only the country.
// Tenancy, for example, is state law in Nigeria (Lagos State Tenancy Law 2011).
// When a proposed place is just the country but the person's own words name a
// state, offer "<State> State, Nigeria" as the place instead.
const NIGERIAN_STATES = [
  "Abia", "Adamawa", "Akwa Ibom", "Anambra", "Bauchi", "Bayelsa", "Benue", "Borno",
  "Cross River", "Delta", "Ebonyi", "Edo", "Ekiti", "Enugu", "Gombe", "Imo", "Jigawa",
  "Kaduna", "Kano", "Katsina", "Kebbi", "Kogi", "Kwara", "Lagos", "Nasarawa", "Niger",
  "Ogun", "Ondo", "Osun", "Oyo", "Plateau", "Rivers", "Sokoto", "Taraba", "Yobe", "Zamfara",
];
// Cities people name instead of their state.
const NIGERIAN_CITIES: Record<string, string> = {
  "Port Harcourt": "Rivers", Ibadan: "Oyo", Ikeja: "Lagos", Lekki: "Lagos", "Benin City": "Edo",
  Calabar: "Cross River", Uyo: "Akwa Ibom", Abeokuta: "Ogun", Owerri: "Imo", Jos: "Plateau",
  Ilorin: "Kwara", Akure: "Ondo", Osogbo: "Osun", Warri: "Delta", Onitsha: "Anambra",
};

export function stateSuggestion(fact: Pick<FactView, "key" | "value" | "source_quote">): string | null {
  if (fact.key !== "jurisdiction") return null;
  const value = fact.value.trim();
  const words = `${fact.source_quote ?? ""} ${value}`;
  // Names that are also ordinary words count only when written as a name.
  const named = (name: string) => new RegExp(`\\b${name}\\b`,
    ["Delta", "Rivers", "Plateau"].includes(name) ? "" : "i").test(words);
  if (/^(federal republic of )?nigeria$/i.test(value) || /,\s*nigeria$/i.test(value)) {
    if (/\bstate\b/i.test(value) || /\bfct\b|federal capital/i.test(value)) return null;
    if (named("Abuja") || named("FCT")) return "Federal Capital Territory, Nigeria";
    // "Niger" is also the start of "Nigeria": only a stand-alone "Niger State" counts.
    const state = NIGERIAN_STATES.find((s) => s === "Niger" ? /\bniger state\b/i.test(words) : named(s))
      ?? Object.entries(NIGERIAN_CITIES).find(([city]) => named(city))?.[1];
    return state ? `${state} State, Nigeria` : null;
  }
  return null;
}
