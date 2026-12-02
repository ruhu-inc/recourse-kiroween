// Who is signed in, for the account row at the bottom of the menu: a name and
// email to show, and how to sign out. AuthGate fills it from Firebase Auth; guests and
// tests get the empty default.
import { createContext, useContext } from "react";

export interface Identity {
  name: string | null;
  email: string | null;
  imageUrl: string | null;
  signOut: (() => void) | null;
}

export const NO_IDENTITY: Identity = { name: null, email: null, imageUrl: null, signOut: null };
export const IdentityContext = createContext<Identity>(NO_IDENTITY);
export const useIdentity = () => useContext(IdentityContext);

/** Two initials from a name, or from the start of an email address. */
export function initials(name: string | null, email: string | null): string {
  const source = (name ?? "").trim() || (email ?? "").split("@")[0];
  const parts = source.split(/[\s._-]+/).filter(Boolean);
  const letters = parts.length > 1 ? parts[0][0] + parts[parts.length - 1][0] : (parts[0] ?? "?").slice(0, 2);
  return letters.toLocaleUpperCase();
}
