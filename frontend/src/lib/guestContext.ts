// What the app needs to know about the visitor's sign-in state: whether this
// is a guest (signed out), how to ask them to sign in, and, right after
// signing in, what to open (the chat that moved into the account, or the
// visitor's words when it couldn't be moved).
import { createContext, useContext } from "react";
import { t } from "../i18n/i18n";
import type { en } from "../i18n/messages/en";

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
  /** Opens Firebase Auth sign-in or sign-up. */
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
  const key = REASON_KEYS[reason] ?? "accountNeeded";
  return { title: t(`signIn.reason.${key}.title`), body: t(`signIn.reason.${key}.body`) };
}

const REASON_KEYS: Record<SignInReason, keyof typeof en.signIn.reason> = {
  free_replies_used: "freeRepliesUsed",
  start_chat: "startChat",
  save_chat: "saveChat",
  practice: "practice",
  directory: "directory",
  invite: "invite",
  account_needed: "accountNeeded",
};
