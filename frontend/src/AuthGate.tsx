import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useState, type ReactNode } from "react";
import { FirebaseAuthModal, useFirebaseAuth, wasSignedIn } from "./lib/firebaseAuth";
import { IdentityContext, type Identity } from "./lib/identity";
import { setTokenProvider } from "./lib/api";
import { Skeleton } from "./components/Skeleton";
import { SignInDialog } from "./components/SignInPrompt";
import { entryFromLink } from "./lib/entry";
import { clearDocumentNames } from "./lib/documentNames";
import { claimGuest, currentGuest, forgetGuest, guestStatus, guestToken, guestWords } from "./lib/guest";
import {
  GuestContext, HandoffContext, SIGNED_IN, type GuestMode, type Handoff, type SignInReason,
} from "./lib/guestContext";

// Where a signed-out visitor arrived wanting to go somewhere that needs an
// account: an emailed firm invitation, Find a lawyer (also `?agent=@handle`
// from a public page) or setting up a practice. The address keeps these so
// the app opens the right screen once they've signed in.
function arrivalReason(search: string): SignInReason | null {
  const params = new URLSearchParams(search);
  if (params.has("invite")) return "invite";
  if (params.has("agent")) return "directory";
  const entry = entryFromLink(search);
  if (entry === "practice") return "practice";
  if (entry === "directory") return "directory";
  return null;
}

// The arrival prompt opens by itself once per tab for the same address, not on
// every reload of it (manual test S1: a fresh load kept opening sign-in).
const ARRIVAL_KEY = "recourse.arrivalPrompted";
function firstArrival(search: string): boolean {
  try {
    if (window.sessionStorage.getItem(ARRIVAL_KEY) === search) return false;
    window.sessionStorage.setItem(ARRIVAL_KEY, search);
  } catch {
    // Storage refused: ask, as before.
  }
  return true;
}

const NO_HANDOFF: Handoff = { openMatterId: null, draft: null };

// Lives inside FirebaseAuthProvider. Signed-out visitors use the app as guests:
// the API signs a guest token on their first message, and they are asked to
// sign in only when they need an account. Once signed in, the guest chat is
// handed to the account before the app loads, so it opens where they left off.
export function AuthGate({ children }: { children: ReactNode }) {
  const { isLoaded, isSignedIn, user, getToken, signOut } = useFirebaseAuth();
  const [prompt, setPrompt] = useState<SignInReason | null>(null);
  const [authModalMode, setAuthModalMode] = useState<"sign_in" | "sign_up" | null>(null);
  const [started, setStarted] = useState(() => currentGuest() !== null);
  const [repliesLeft, setRepliesLeft] = useState<number | null>(null);
  const [handoff, setHandoff] = useState<Handoff | null>(null);

  // Register before child effects issue their initial API requests.
  useLayoutEffect(() => {
    if (!isLoaded) return;
    if (isSignedIn) setTokenProvider(() => getToken());
    else setTokenProvider(guestToken);
    return () => setTokenProvider(null);
  }, [isLoaded, isSignedIn, getToken]);

  // Signed in with a guest chat on this device: hand it to the account first.
  // On sign-out, clear device-remembered document names from localStorage.
  useEffect(() => {
    if (!isLoaded) return;
    if (!isSignedIn) {
      clearDocumentNames();
      setHandoff(null);
      return;
    }
    const guest = currentGuest();
    if (!guest) { setHandoff(NO_HANDOFF); return; }
    let cancelled = false;
    (async () => {
      let next: Handoff = NO_HANDOFF;
      let handoffSucceeded = false;
      try {
        const result = await claimGuest(guest.token);
        if (result.outcome === "adopted") {
          next = { openMatterId: result.matter_ids[0] ?? null, draft: null };
        } else if (result.outcome === "not_claimable") {
          // An existing account can't take the guest chat: carry the
          // visitor's words into a new chat instead.
          next = { openMatterId: null, draft: (await guestWords(guest.token)) || null };
        }
        handoffSucceeded = true;
      } catch {
        // Keep the guest chat intact until it succeeds or expires.
      }
      if (cancelled) return;
      if (handoffSucceeded) {
        forgetGuest();
        setStarted(false);
      }
      setHandoff(next);
    })();
    return () => { cancelled = true; };
  }, [isLoaded, isSignedIn]);

  const refreshAllowance = useCallback(() => {
    if (!currentGuest()) return;
    guestStatus()
      .then((s) => setRepliesLeft(Math.max(0, s.free_replies - s.replies_used)))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!isLoaded || isSignedIn) return;
    const reason = typeof window === "undefined" ? null : arrivalReason(window.location.search);
    if (reason && firstArrival(window.location.search)) setPrompt(reason);
    if (started) refreshAllowance();
  }, [isLoaded, isSignedIn]);

  const openAuth = useCallback((mode: "sign_in" | "sign_up") => {
    setPrompt(null);
    setAuthModalMode(mode);
  }, []);

  const guest: GuestMode = useMemo(() => ({
    active: true,
    started,
    requireSignIn: setPrompt,
    repliesLeft,
    refreshAllowance,
    markStarted: () => setStarted(true),
    openAuth,
  }), [started, repliesLeft, refreshAllowance, openAuth]);

  if (!isLoaded || (isSignedIn && handoff === null)) {
    // Someone who was signed in sees the app's own layout while their account
    // is re-checked; placeholders fade in only if it takes longer than 200ms.
    if ((isSignedIn || (!isLoaded && wasSignedIn())) && !currentGuest()) {
      return (
        <div className="app-shell-loading skeleton-delayed">
          <Skeleton label="Loading your chats" variant="shell" />
        </div>
      );
    }
    return (
      <div className="app app-single">
        <div className="empty-state skeleton-delayed">
          <Skeleton label={isSignedIn && currentGuest() ? "Saving your chat to your account" : "Loading"} variant="page" />
        </div>
      </div>
    );
  }

  if (isSignedIn) {
    // Name and email for the account row at the bottom of the menu.
    const identity: Identity = {
      name: user?.displayName ?? null,
      email: user?.email ?? null,
      imageUrl: user?.photoURL ?? null,
      signOut: () => { void signOut().then(() => { window.location.assign("/"); }); },
    };
    return (
      <GuestContext.Provider value={SIGNED_IN}>
        <HandoffContext.Provider value={handoff ?? NO_HANDOFF}>
          <IdentityContext.Provider value={identity}>
            <Fragment key="account">{children}</Fragment>
          </IdentityContext.Provider>
        </HandoffContext.Provider>
      </GuestContext.Provider>
    );
  }

  return (
    <GuestContext.Provider value={guest}>
      <HandoffContext.Provider value={NO_HANDOFF}>
        <Fragment key="guest">{children}</Fragment>
        {prompt && <SignInDialog reason={prompt} onSignIn={() => openAuth("sign_in")}
          onClose={() => setPrompt(null)} />}
        {authModalMode && (
          <FirebaseAuthModal initialMode={authModalMode} onClose={() => setAuthModalMode(null)} />
        )}
      </HandoffContext.Provider>
    </GuestContext.Provider>
  );
}
