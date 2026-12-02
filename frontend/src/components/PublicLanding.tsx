import { useEffect, useState, type ReactNode } from "react";
import { ArrowLeft, Briefcase, MessageSquareText, ShieldCheck, UserSearch } from "lucide-react";
import { BrandMark } from "./BrandMark";
import { ThemeToggle } from "./ThemeToggle";
import { publicCoverage, type Coverage } from "../lib/api";
import { saveRole } from "../lib/accountRole";
import { type EntryPath } from "../lib/entry";
import { handleFormatHint, normalizeHandle } from "../lib/handles";

export interface PublicLandingProps {
  // The Firebase Auth sign-in card, drawn by AuthGate once a path is chosen.
  signIn: ReactNode;
  // Records where the visitor wants to go after signing in.
  onChoose: (path: EntryPath | null) => void;
  // Injected in tests; defaults to the unauthenticated coverage call.
  loadCoverage?: (signal?: AbortSignal) => Promise<Coverage>;
  // Opens a public profile page; defaults to a full page load.
  openProfile?: (path: string) => void;
  // Arrived from an emailed firm invitation: the sign-in card says which email to use.
  invited?: boolean;
  initialPath?: EntryPath | null;
}

type CoverageState = { status: "loading" } | { status: "ready"; coverage: Coverage } | { status: "failed" };

const PATHS: Array<{ id: EntryPath; title: string; text: string; cta: string; icon: ReactNode }> = [
  {
    id: "chat",
    title: "Describe a problem",
    text: "Tell your personal agent what happened, in your own words. It keeps track of the facts and checks each one with you.",
    cta: "Start with my problem",
    icon: <MessageSquareText size={20} aria-hidden="true" />,
  },
  {
    id: "directory",
    title: "Find a lawyer",
    text: "Search lawyers and firms by area and place. You see exactly what would be shared before anything is sent.",
    cta: "Find a lawyer",
    icon: <UserSearch size={20} aria-hidden="true" />,
  },
  {
    id: "practice",
    title: "Join as a lawyer or firm",
    text: "Set up an agent that answers enquiries within rules you set, and review what it prepares before it goes out.",
    cta: "Set up my practice",
    icon: <Briefcase size={20} aria-hidden="true" />,
  },
];

const SIGN_IN_LEAD: Record<EntryPath, string> = {
  chat: "Sign in to start a private chat with your agent.",
  directory: "Sign in to search the directory and contact a lawyer's agent.",
  practice: "Sign in to set up your practice. One account works for your own matters too.",
};

// What a visitor who is not signed in sees (personal-agent Requirement 16.5):
// what the service does, current coverage, and the three ways in. It shows no
// matter or registry data, since both need a session; a lawyer's public page
// is reachable by handle because `/@handle` is public.
export function PublicLanding({
  signIn,
  onChoose,
  loadCoverage = publicCoverage,
  openProfile = (path) => window.location.assign(path),
  initialPath = null,
  invited = false,
}: PublicLandingProps) {
  const [coverage, setCoverage] = useState<CoverageState>({ status: "loading" });
  const [path, setPath] = useState<EntryPath | null>(initialPath);
  const [handle, setHandle] = useState("");
  const [handleError, setHandleError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    loadCoverage(controller.signal)
      .then((value) => setCoverage({ status: "ready", coverage: value }))
      .catch(() => { if (!controller.signal.aborted) setCoverage({ status: "failed" }); });
    return () => controller.abort();
  }, [loadCoverage]);

  function choose(next: EntryPath) {
    if (next === "practice") saveRole("professional");
    setPath(next);
    onChoose(next);
  }

  function lookUp(e: React.FormEvent) {
    e.preventDefault();
    const hint = handleFormatHint(handle);
    if (hint) { setHandleError(hint); return; }
    setHandleError(null);
    openProfile(`/@${normalizeHandle(handle)}`);
  }

  if (path) {
    return (
      <main className="signin-state">
        <BrandMark />
        <p className="signin-lead">{invited
          ? "You've been invited to join a firm. Sign in, or create an account, with the email address the invitation was sent to."
          : SIGN_IN_LEAD[path]}</p>
        {signIn}
        <button type="button" className="link-btn" onClick={() => { setPath(null); onChoose(null); }}>
          <ArrowLeft size={14} aria-hidden="true" /> Back
        </button>
        <p className="signin-note">One account for everyone. If you're a lawyer or law firm,
          you'll set up your practice after signing in.</p>
      </main>
    );
  }

  return (
    <main className="landing">
      <header className="landing-bar">
        <BrandMark />
        <div className="landing-bar-actions">
          <ThemeToggle />
          <button type="button" className="secondary" onClick={() => choose("chat")}>Sign in</button>
        </div>
      </header>

      <section className="landing-hero" aria-labelledby="landing-title">
        <h1 id="landing-title">Legal help, with you in control of what is shared</h1>
        <p className="landing-lede">
          Recourse gives you a personal AI agent that helps you understand and prepare your legal matter,
          and can contact lawyers' agents for you, but only with your approval. It prepares; it is not a
          lawyer and does not give legal advice.
        </p>
      </section>

      <section className="landing-paths" aria-label="Ways to start">
        {PATHS.map((item) => (
          <article key={item.id} className="landing-path">
            <span className="landing-path-icon">{item.icon}</span>
            <h2>{item.title}</h2>
            <p>{item.text}</p>
            <button type="button" className={item.id === "chat" ? "primary" : "secondary"}
              onClick={() => choose(item.id)}>{item.cta}</button>
            {item.id === "directory" && (
              <form className="landing-handle" onSubmit={lookUp} noValidate>
                <label className="field-label">Know their handle?
                  <span className="landing-handle-row">
                    <input value={handle} placeholder="@amara-okafor" maxLength={254}
                      aria-invalid={handleError ? true : undefined}
                      aria-describedby={handleError ? "landing-handle-error" : undefined}
                      onChange={(e) => { setHandle(e.target.value); setHandleError(null); }} />
                    <button type="submit" className="secondary" disabled={!handle.trim()}>Open</button>
                  </span>
                </label>
                {handleError && <p id="landing-handle-error" className="error small">{handleError}</p>}
              </form>
            )}
          </article>
        ))}
      </section>

      <section className="landing-coverage" aria-labelledby="landing-coverage-title">
        <h2 id="landing-coverage-title"><ShieldCheck size={18} aria-hidden="true" /> What is covered today</h2>
        {coverage.status === "loading" && <p className="muted" role="status">Checking current coverage…</p>}
        {coverage.status === "failed" && <p className="muted" role="status">
          Coverage is unavailable right now. You can still sign in; your agent will tell you what it can help with.
        </p>}
        {coverage.status === "ready" && <>
          <dl className="landing-coverage-list">
            <div><dt>Catalogued Corpus Jurisdictions</dt>
              <dd>{coverage.coverage.jurisdictions.length ? coverage.coverage.jurisdictions.map(jurisdictionName).join(", ") : "No reviewed jurisdiction yet"}</dd></div>
            {((coverage.coverage.public_api_jurisdictions?.length ?? 0) > 0 || (coverage.coverage.grounded_jurisdictions?.length ?? 0) > 0) && (
              <div><dt>Non-Binding Research Adapters</dt>
                <dd>{Array.from(new Set([...(coverage.coverage.public_api_jurisdictions ?? []), ...(coverage.coverage.grounded_jurisdictions ?? [])])).map(jurisdictionName).join(", ")}</dd></div>
            )}
            <div><dt>Languages</dt>
              <dd>{coverage.coverage.languages.length ? coverage.coverage.languages.map(languageName).join(", ") : "English"}</dd></div>
          </dl>
          {coverage.coverage.note && <p className="muted small">{coverage.coverage.note}</p>}
        </>}
        <p className="muted small">
          Outside these, your agent can still help you organise your facts and find a lawyer, but it will not give a legal answer.
        </p>
      </section>
    </main>
  );
}

function jurisdictionName(code: string): string {
  const trimmed = code.trim();
  const upper = trimmed.toUpperCase();
  const labels: Record<string, string> = {
    NG: "Nigeria (NG)",
    EU: "European Union (EU)",
    UK: "United Kingdom (UK)",
    "US-FED": "US Federal (US-FED)",
    "US-CA": "California (US-CA)",
    "US-NY": "New York (US-NY)",
  };
  return labels[upper] ?? trimmed;
}

function languageName(code: string): string {
  try {
    return new Intl.DisplayNames(["en"], { type: "language" }).of(code) ?? code;
  } catch {
    return code;
  }
}
