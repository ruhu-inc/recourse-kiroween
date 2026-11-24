import { useLayoutEffect, type ReactNode } from "react";
import { SignIn, useAuth } from "@clerk/react";
import { setTokenProvider } from "./lib/api";
import { Skeleton } from "./components/Skeleton";
import { PublicLanding } from "./components/PublicLanding";
import { entryFromLink, withEntry } from "./lib/entry";

// Clerk's sign-in card, drawn with the Recourse design tokens so it follows the
// light and dark themes. Clerk supplies the heading, so the page adds only the
// brand mark above it.
const signInAppearance = {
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

// Lives inside ClerkProvider. Registers the API token provider from Clerk's
// session (getToken), shows Clerk sign-in when signed out, and only renders the
// app once a real session exists. No fake token is ever produced.
export function AuthGate({ children }: { children: ReactNode }) {
  const { isLoaded, isSignedIn, getToken } = useAuth();

  // Register before child effects issue their initial API requests.
  useLayoutEffect(() => {
    if (isSignedIn) {
      // The API client calls this before every request and sends the result as
      // a Bearer token. Returns null when no session token is available.
      setTokenProvider(() => getToken());
    } else {
      setTokenProvider(null);
    }
    return () => setTokenProvider(null);
  }, [isSignedIn, getToken]);

  if (!isLoaded) {
    return (
      <div className="app app-single">
        <div className="empty-state">
          <Skeleton label="Loading your account" variant="page" />
        </div>
      </div>
    );
  }

  if (!isSignedIn) {
    // A visitor first sees what the service does and chooses a way in. A
    // sign-in already under way (Clerk keeps its step in the hash) or a path
    // chosen earlier goes straight to the sign-in card.
    const started = typeof window !== "undefined" && window.location.hash.length > 1;
    const chosen = typeof window !== "undefined" ? entryFromLink(window.location.search) : null;
    // Someone opening an emailed firm invitation goes straight to signing in.
    const invited = typeof window !== "undefined" && new URLSearchParams(window.location.search).has("invite");
    return (
      <div className="app app-single">
        <PublicLanding
          initialPath={chosen ?? (invited ? "practice" : started ? "chat" : null)}
          invited={invited}
          onChoose={(path) => window.history.replaceState(window.history.state, "",
            withEntry(window.location.href, path))}
          signIn={<SignIn routing="hash" appearance={signInAppearance} />}
        />
      </div>
    );
  }

  return <>{children}</>;
}
