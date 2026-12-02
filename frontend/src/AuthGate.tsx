import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useState, type ReactNode } from "react";
import { useAuth, useClerk } from "@clerk/react";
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

// Clerk's sign-in card, drawn with the Recourse design tokens so it follows the
// light and dark themes.
export const signInAppearance = {
  variables: {
    colorPrimary: "var(--color-primary)",
    colorPrimaryForeground: "var(--color-on-primary)",
    colorDanger: "var(--color-danger-text)",
    colorBackground: "var(--color-surface)",
    colorForeground: "var(--color-text)",
    colorMutedForeground: "var(--color-text-subtle)",
    colorInput: "var(--color-field)",
    colorInputForeground: "var(--color-text)",
    colorBorder: "var(--color-border)",
    colorRing: "var(--color-focus-ring)",
    colorNeutral: "var(--color-text)",
    fontFamily: "var(--font-sans)",
    borderRadius: "var(--radius-md)",
  },
  elements: {
    cardBox: { boxShadow: "var(--shadow-md)", border: "1px solid var(--color-border)" },
    headerTitle: { fontFamily: "var(--font-serif)", fontWeight: 600, letterSpacing: "-0.01em" },
    formButtonPrimary: { boxShadow: "none" },
    // Clerk derives these borders from colorNeutral, which it cannot do from a
    // CSS variable, so they are set directly.
    socialButtonsBlockButton: { border: "1px solid var(--color-border-strong)", boxShadow: "none" },
    dividerLine: { background: "var(--color-border)" },
  },
};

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

const NO_HANDOFF: Handoff = { openMatterId: null, draft: null };

// Lives inside ClerkProvider. Signed-out visitors use the app as guests: the
// API signs a guest token on their first message, and they are asked to sign
// in only when they need an account. Once signed in, the guest chat is handed
// to the account before the app loads, so it opens where they left off.
export function AuthGate({ children }: { children: ReactNode }) {
  const { isLoaded, isSignedIn, getToken } = useAuth();
  const clerk = useClerk();
  const [prompt, setPrompt] = useState<SignInReason | null>(null);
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
    if (reason) setPrompt(reason);
    if (started) refreshAllowance();
  }, [isLoaded, isSignedIn]);

  const openAuth = useCallback((mode: "sign_in" | "sign_up") => {
    setPrompt(null);
    // Back to this page afterwards, keeping `?start=`, `?agent=` or `?invite=`.
    const back = window.location.href;
    if (mode === "sign_up") {
      clerk.openSignUp({ appearance: signInAppearance, forceRedirectUrl: back, signInForceRedirectUrl: back });
    } else {
      clerk.openSignIn({ appearance: signInAppearance, withSignUp: true, forceRedirectUrl: back,
        signUpForceRedirectUrl: back });
    }
  }, [clerk]);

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
    return (
      <div className="app app-single">
        <div className="empty-state">
          <Skeleton label={isSignedIn && currentGuest() ? "Saving your chat to your account" : "Loading"} variant="page" />
        </div>
      </div>
    );
  }

  if (isSignedIn) {
    // Name and email for the account row at the bottom of the menu.
    const user = clerk.user;
    const identity: Identity = {
      name: user?.fullName ?? null,
      email: user?.primaryEmailAddress?.emailAddress ?? null,
      imageUrl: user?.hasImage ? user.imageUrl : null,
      signOut: clerk.signOut ? () => { void clerk.signOut({ redirectUrl: "/" }); } : null,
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
      </HandoffContext.Provider>
    </GuestContext.Provider>
  );
}
