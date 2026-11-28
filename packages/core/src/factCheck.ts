// The questions asked about each detail an agent noted ("Is this right?"),
// worded the same on the web and in the mobile apps. Nothing is used or
// shared until the person confirms it.
import type { FactView } from "./api";

export type Choice = "confirm" | "reject" | "skip";

// `laterPlace` names where an unanswered detail waits: the web app keeps it
// in the Inspector, the mobile apps in the chat's Facts screen.
export function factCheckOptions(
  fact: FactView, agentName: string, laterPlace = "in the Inspector under Facts",
): { id: Choice; label: string; detail: string }[] {
  const place = fact.key === "jurisdiction";
  return [
    { id: "confirm", label: "Yes, that's right",
      detail: place ? `${agentName} will use this law for the matter.` : `${agentName} can use it for this matter.` },
    { id: "reject", label: place ? "No, that's not where this is happening" : "No, that's wrong",
      detail: `It won't be used or shared. Tell ${agentName} the right detail in your message.` },
    { id: "skip", label: "Not sure yet",
      detail: `Leave it for now. It stays ${laterPlace}.` },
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
