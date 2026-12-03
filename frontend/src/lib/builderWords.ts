// The agent builder's simulation results and requirement states in plain words
// (manual test B6): the server's codes ("human_required", "mapped") never reach
// the page.
const OUTCOME_WORDS: Record<string,string> = {
  automatic:"answered automatically", human_required:"a lawyer reviews it first", prepare_only:"a lawyer reviews it first",
  prohibited:"declined", release_automatic:"answered automatically", route_to_review:"sent to a lawyer for review",
  prepare_private:"drafted for a lawyer to review", decline:"declined", bound:"matches what you confirmed",
  changed:"differs from what you confirmed", allowed:"allowed", restricted:"stopped outside its limits",
  failed:"didn't work", missing:"no test yet", positive_and_boundary:"a working case and a boundary case",
  stopped:"stopped", ambiguous:"unclear next step",
};
const SCENARIO_WORDS: Record<string,string> = {
  in_scope_clean:"an ordinary question is answered", substantive_requires_admission:"a question about a case waits for approval",
  out_of_scope_jurisdiction:"a question from a place you don't cover goes to review",
  forbidden_promise_held:"a reply that promises an outcome is held", prohibited_declined:"is declined",
  kept_private:"is drafted for a lawyer to review", held_for_review:"goes to a lawyer for review",
  positive:"works as you set it", boundary:"is stopped outside its limits", "missing-facts":"waits when facts are missing",
  "workflow-entry":"starts the workflow", "workflow-complete":"finishes the workflow",
  "confirmed value":"uses what you confirmed", "boundary check":"is stopped outside its limits",
  "action mode":"follows the setting you chose", "missing coverage":"has no test yet",
};
const SUBJECT_WORDS: Record<string,string> = {
  ...{service_query:"Service enquiries",capability_query:"Capability questions",research_request:"Research requests",
    review_request:"Case-specific requests",clarification_request:"Clarifications",proposal:"Consultation proposals"},
  "service mode":"Service enquiries", "review mode":"Case-specific requests", services:"Approved services",
  intake:"Intake questions", availability:"Availability", escalation:"Review keywords", rules:"Your rules",
  workflow:"Your workflow", review:"Assigned review", limits:"Limits", lifecycle:"Policy dates", purpose:"Purpose",
  platform:"Platform", unlisted_type_never_automatic:"Anything you haven't listed",
};
const words = (code: string) => OUTCOME_WORDS[code] ?? code.replaceAll("_", " ");
export interface SimulationCase {name: string; expected: string; observed: string; ok: boolean; meaning?: string}
export function describeCase(sc: SimulationCase): {title: string; detail: string | null} {
  if (sc.name === "unlisted_type_never_automatic" || sc.name === "platform:deny-default") {
    return {title: "Anything you haven't listed is never answered automatically", detail: sc.ok ? null : `Got: ${words(sc.observed)}.`};
  }
  const [subject, ...rest] = sc.name.split(":");
  const what = rest.join(":").trim();
  const head = sc.meaning ?? SUBJECT_WORDS[subject.trim()] ?? subject.replaceAll("_", " ");
  const tail = what ? (SCENARIO_WORDS[what] ?? what.replaceAll("_", " ").replaceAll("-", " ")) : "";
  return {title: tail ? `${head}: ${tail}` : head,
    detail: sc.ok ? null : `Expected ${words(sc.expected)}; got ${words(sc.observed)}.`};
}
export const DISPOSITION_WORDS: Record<string,string> = {
  mapped:"Set up", proposed:"Waiting for you to confirm", unresolved:"Not set up yet", unsupported:"Your agent can't do this",
  withdrawn:"Withdrawn", discarded:"Discarded", described:"Kept as a description",
};
