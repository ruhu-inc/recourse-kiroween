import { useLayoutEffect, type ReactNode } from "react";
import { SignIn, useAuth } from "@clerk/react";
import { setTokenProvider } from "./lib/api";
import { Skeleton } from "./components/Skeleton";
import { BrandMark } from "./components/BrandMark";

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
    return (
      <div className="app app-single">
        <main className="signin-state">
          <BrandMark />
          <SignIn routing="hash" appearance={signInAppearance} />
          <p className="signin-note">One account for everyone. If you're a lawyer or law firm,
            you'll set up your practice after signing in.</p>
        </main>
      </div>
    );
  }

  return <>{children}</>;
}
