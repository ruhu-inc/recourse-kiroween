// What the app needs to know about the visitor's sign-in state: whether this
// is a guest (signed out), how to ask them to sign in, and, right after
// signing in, what to open (the chat that moved into the account, or the
// visitor's words when it couldn't be moved).
import { createContext, useContext } from "react";

export type SignInReason =
  | "free_replies_used" // the guest's free replies are used up
  | "account_needed" // an action only accounts can take
  | "start_chat" // guest chat is off or busy, so the first message needs an account
  | "save_chat" // the guest chose to keep the chat
  | "practice" // setting up as a lawyer or firm
  | "directory" // finding a lawyer
  | "invite"; // an emailed firm invitation

export interface GuestMode {
  /** True for a signed-out visitor. */
  active: boolean;
  /** True once a guest chat has started on this device. */
  started: boolean;
  /** Asks the visitor to sign in, saying why. */
  requireSignIn: (reason: SignInReason) => void;
  /** Free replies left, when known. */
  repliesLeft: number | null;
  /** Called after a reply so the count stays current. */
  refreshAllowance: () => void;
  /** Marks the guest session as started (after the first send). */
  markStarted: () => void;
  /** Opens Clerk's sign-in or sign-up. */
  openAuth: (mode: "sign_in" | "sign_up") => void;
}

export interface Handoff {
  /** The chat that moved into the account on sign-in, to open first. */
  openMatterId: string | null;
  /** The visitor's own words, when the guest chat couldn't be moved. */
  draft: string | null;
}

export const SIGNED_IN: GuestMode = {
  active: false, started: false, requireSignIn: () => undefined,
  repliesLeft: null, refreshAllowance: () => undefined, markStarted: () => undefined,
  openAuth: () => undefined,
};

export const GuestContext = createContext<GuestMode>(SIGNED_IN);
export const HandoffContext = createContext<Handoff>({ openMatterId: null, draft: null });

export const useGuest = () => useContext(GuestContext);
export const useHandoff = () => useContext(HandoffContext);

/** The sentence shown above the sign-in buttons for each reason. */
export function signInMessage(reason: SignInReason): { title: string; body: string } {
  switch (reason) {
    case "free_replies_used":
      return { title: "Sign in to keep going",
        body: "You've used your free replies. Sign in and this chat moves into your account, so nothing is lost." };
    case "start_chat":
      return { title: "Sign in to start your chat",
        body: "Your agent needs an account to reply. What you typed stays in the box." };
    case "save_chat":
      return { title: "Save this chat",
        body: "Sign in and this chat moves into your account. Without an account it's deleted after 24 hours." };
    case "practice":
      return { title: "Sign in to set up your practice",
        body: "Lawyers and firms need an account to build and publish an agent." };
    case "directory":
      return { title: "Sign in to find a lawyer",
        body: "You'll see exactly what would be shared with a lawyer before anything is sent, and that needs an account." };
    case "invite":
      return { title: "Sign in to join your firm",
        body: "Sign in with the email address the invitation was sent to." };
    default:
      return { title: "Sign in to do that",
        body: "This needs an account. Your chat so far moves into it when you sign in." };
  }
}
