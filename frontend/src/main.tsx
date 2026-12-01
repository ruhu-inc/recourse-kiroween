import React from "react";
import ReactDOM from "react-dom/client";
import { ClerkProvider } from "@clerk/react";
import { AuthGate } from "./AuthGate";
import { App } from "./App";
import { ToastProvider } from "./components/Toast";
import "@fontsource-variable/inter";
import "@fontsource-variable/source-serif-4/opsz.css";
import "@fontsource-variable/jetbrains-mono";
import "./styles.css";
import { initLanguage, useLanguage } from "./i18n/i18n";
import { clerkLocalization } from "./i18n/clerkLocalization";
import { PreviewBanner } from "./i18n/LanguagePicker";

function LocalizedClerkProvider({ publishableKey, children }: {
  publishableKey: string;
  children: React.ReactNode;
}) {
  const { language } = useLanguage();
  return (
    <ClerkProvider publishableKey={publishableKey} localization={clerkLocalization(language)}>
      {children}
    </ClerkProvider>
  );
}

// Real Clerk authentication only. With no publishable key the app refuses to
// render an authenticated experience and shows an explicit "not configured"
// screen — there is no dev/fake token fallback.
const publishableKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY;

const root = ReactDOM.createRoot(document.getElementById("root")!);

if (!publishableKey) {
  root.render(
    <React.StrictMode>
      <div className="app app-single">
        <div className="empty-state">
          <h1>Authentication is not configured</h1>
          <p>
            This deployment has no Clerk publishable key
            (<code>VITE_CLERK_PUBLISHABLE_KEY</code>). Sign-in is unavailable and
            the application will not issue requests. Configure a Clerk key to
            enable authentication.
          </p>
        </div>
      </div>
    </React.StrictMode>
  );
} else {
  // The interface language is loaded before the first paint, so no screen
  // starts in English and switches (.kiro/drafts/multilingual, Requirement 2).
  void initLanguage().finally(() => root.render(
    <React.StrictMode>
      <LocalizedClerkProvider publishableKey={publishableKey}>
        <ToastProvider>
          <PreviewBanner />
          <AuthGate>
            <App />
          </AuthGate>
        </ToastProvider>
      </LocalizedClerkProvider>
    </React.StrictMode>
  ));
}
