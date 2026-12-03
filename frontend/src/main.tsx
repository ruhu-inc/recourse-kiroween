import React from "react";
import ReactDOM from "react-dom/client";
import { AuthGate } from "./AuthGate";
import { App } from "./App";
import { ToastProvider } from "./components/Toast";
import { ErrorBoundary } from "./components/ErrorBoundary";
import "@fontsource-variable/inter";
import "@fontsource-variable/source-serif-4/opsz.css";
import "@fontsource-variable/jetbrains-mono";
import "./styles.css";
import { initLanguage } from "./i18n/i18n";
import { PreviewBanner } from "./i18n/LanguagePicker";
import { FirebaseAuthProvider, firebaseConfigFromEnv } from "./lib/firebaseAuth";

// Real Firebase Authentication only. With no Firebase web config the app
// refuses to render an authenticated experience and shows an explicit
// "not configured" screen — there is no dev/fake token fallback.
const firebaseConfig = firebaseConfigFromEnv();

const root = ReactDOM.createRoot(document.getElementById("root")!);

if (!firebaseConfig) {
  root.render(
    <React.StrictMode>
      <div className="app app-single">
        <div className="empty-state">
          <h1>Authentication is not configured</h1>
          <p>
            This deployment has no Firebase Auth configuration
            (<code>VITE_FIREBASE_API_KEY</code>, <code>VITE_FIREBASE_AUTH_DOMAIN</code>,
            <code>VITE_FIREBASE_PROJECT_ID</code>). Sign-in is unavailable and
            the application will not issue requests.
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
      <ErrorBoundary>
        <FirebaseAuthProvider config={firebaseConfig}>
          <ToastProvider>
            <PreviewBanner />
            <AuthGate>
              <App />
            </AuthGate>
          </ToastProvider>
        </FirebaseAuthProvider>
      </ErrorBoundary>
    </React.StrictMode>
  ));
}
