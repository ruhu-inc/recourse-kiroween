import { useLayoutEffect, type ReactNode } from "react";
import { SignIn, useAuth } from "@clerk/react";
import { setTokenProvider } from "./lib/api";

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
          <p className="muted">Loading…</p>
        </div>
      </div>
    );
  }

  if (!isSignedIn) {
    return (
      <div className="app app-single">
        <div className="empty-state signin-state">
          <h1>Sign in to Recourse</h1>
          <SignIn routing="hash" />
        </div>
      </div>
    );
  }

  return <>{children}</>;
}
