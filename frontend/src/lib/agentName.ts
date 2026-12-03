// What to call the person's own agent. Until they name it, it has the API's
// default name, which reads like a broken placeholder in a sentence ("Tell
// Personal agent what happened"), so the app says "your agent" instead.

// The API's name for an agent nobody has named yet (backend display_names.py).
export const DEFAULT_AGENT_NAME = "Personal agent";
export const AGENT_NAME_MAX = 40;

/** The name the person chose for their agent, or null while it has the default. */
export function chosenAgentName(displayName?: string | null): string | null {
  const name = displayName?.trim();
  return name && name !== DEFAULT_AGENT_NAME ? name : null;
}

/**
 * How to refer to the agent in a sentence: its chosen name, else "your agent"
 * (`yourAgent` is the translated "Your agent"), lower-cased unless it starts
 * the sentence.
 */
export function agentInSentence(displayName: string | null | undefined, yourAgent: string,
  { start = false }: { start?: boolean } = {}): string {
  const chosen = chosenAgentName(displayName);
  if (chosen) return chosen;
  return start ? yourAgent : yourAgent.charAt(0).toLocaleLowerCase() + yourAgent.slice(1);
}
