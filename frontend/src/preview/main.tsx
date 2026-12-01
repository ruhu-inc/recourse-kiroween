// Dev-only design preview (preview.html). Renders the real screens against
// in-memory fixtures so the design system can be reviewed without a backend
// or sign-in. Pick a screen with the hash: #client, #console, #system.
import React, { useEffect, useState } from "react";
import ReactDOM from "react-dom/client";
import { installFixtures } from "./fixtures";
import { api } from "../lib/api";
import { App } from "../App";
import { ToastProvider } from "../components/Toast";
import { ProfessionalConsole } from "../components/ProfessionalConsole";
import { BrandMark } from "../components/BrandMark";
import { ThemeToggle } from "../components/ThemeToggle";
import "@fontsource-variable/inter";
import "@fontsource-variable/source-serif-4/opsz.css";
import "@fontsource-variable/jetbrains-mono";
import "../styles.css";
import { initLanguage } from "../i18n/i18n";
import { PreviewBanner } from "../i18n/LanguagePicker";

installFixtures();
// #new: a brand-new account (chooses how to use Recourse).
// #personal: someone using Recourse for their own matters, with no practice.
const START = location.hash.replace("#", "");
if (START === "new" || START === "personal") {
  Object.assign(api, {
    myProfiles: async () => [],
    account: async () => ({ account_role: null, has_practice: false }),
    // Saving the choice must not report a practice this account does not have.
    // Records what was saved, so browser tests can check it reached the account.
    setAccountRole: async (role: "personal" | "professional") => {
      (globalThis as { __savedAccountRole?: string }).__savedAccountRole = role;
      return { account_role: role, has_practice: false };
    },
  });
  if (START === "new") Object.assign(api, { listMatters: async () => ({ matters: [] }) });
  try { localStorage.removeItem("recourse-account-role"); } catch { /* preview only */ }
}

const SCREENS = ["client", "console", "new", "personal", "live"] as const;
type Screen = (typeof SCREENS)[number];

function current(): Screen {
  const hash = location.hash.replace("#", "");
  return (SCREENS as readonly string[]).includes(hash) ? (hash as Screen) : "client";
}

function Preview() {
  const [screen, setScreen] = useState<Screen>(current);
  useEffect(() => {
    const onHash = () => setScreen(current());
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);
  return <>
    {(screen === "client" || screen === "new" || screen === "personal") && <App key={screen} />}
    {(screen === "console" || screen === "live") && <div className="app app-single">
      <div className="mode-switch">
        <BrandMark />
        <a className="link-btn" href="#client">&larr; Back to my agent</a>
        <ThemeToggle />
      </div>
      <main>
        <ProfessionalConsole key={screen} />
      </main>
    </div>}
  </>;
}

// `?lang=fr&preview=1` opens a language in review, as in the app.
void initLanguage().finally(() => ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><ToastProvider><PreviewBanner /><Preview /></ToastProvider></React.StrictMode>
));
