// How someone uses Recourse: for their own legal matters ("personal"), or as a
// lawyer or firm that also has agents acting for it ("professional"). Lawyers
// keep their own chats too. Owning a professional profile always makes the
// account a professional one; until then the choice made after sign-up is
// saved on the account (and cached on this device, so the right view shows
// before the account loads, and a choice made offline is not lost). It only
// decides what the app shows first; it grants nothing.
export type AccountRole = "personal" | "professional";
const KEY = "recourse-account-role";

export function savedRole(): AccountRole | null {
  try {
    const value = localStorage.getItem(KEY);
    return value === "personal" || value === "professional" ? value : null;
  } catch {
    return null;
  }
}

export function saveRole(role: AccountRole): void {
  try { localStorage.setItem(KEY, role); } catch { /* storage blocked: asked again next time */ }
}

export function accountRole(
  account: { account_role: AccountRole | null; has_practice: boolean } | null,
  cached: AccountRole | null,
  professionalAgents: number,
): AccountRole | null {
  if (account?.has_practice || professionalAgents > 0) return "professional";
  return account?.account_role ?? cached;
}
