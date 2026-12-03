import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { initializeApp, getApps, type FirebaseOptions } from "firebase/app";
import {
  createUserWithEmailAndPassword,
  getAuth,
  GoogleAuthProvider,
  onAuthStateChanged,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
  signInWithPopup,
  signOut as firebaseSignOut,
  type Auth,
  type User as FirebaseUser,
} from "firebase/auth";
import { X } from "lucide-react";
import { useT } from "../i18n/i18n";
import "../styles/ux-account.css";

export interface AuthState {
  isLoaded: boolean;
  isSignedIn: boolean;
  user: {
    uid: string;
    displayName: string | null;
    email: string | null;
    photoURL: string | null;
  } | null;
  getToken: () => Promise<string | null>;
  signOut: () => Promise<void>;
  signInWithEmail: (email: string, password: string) => Promise<void>;
  signUpWithEmail: (email: string, password: string) => Promise<void>;
  signInWithGoogle: () => Promise<void>;
  resetPassword: (email: string) => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function firebaseConfigFromEnv(): FirebaseOptions | null {
  const apiKey = import.meta.env.VITE_FIREBASE_API_KEY?.trim();
  const authDomain = import.meta.env.VITE_FIREBASE_AUTH_DOMAIN?.trim();
  const projectId = import.meta.env.VITE_FIREBASE_PROJECT_ID?.trim();
  if (!apiKey || !authDomain || !projectId) return null;
  return {
    apiKey,
    authDomain,
    projectId,
    appId: import.meta.env.VITE_FIREBASE_APP_ID?.trim() || undefined,
  };
}

let cachedAuth: Auth | null = null;

function initFirebaseAuth(config: FirebaseOptions): Auth {
  if (cachedAuth) return cachedAuth;
  const app = getApps().length > 0 ? getApps()[0] : initializeApp(config);
  cachedAuth = getAuth(app);
  return cachedAuth;
}

export function FirebaseAuthProvider({
  config,
  children,
}: {
  config: FirebaseOptions;
  children: ReactNode;
}) {
  const auth = useMemo(() => initFirebaseAuth(config), [config]);
  const [isLoaded, setIsLoaded] = useState(false);
  const [fbUser, setFbUser] = useState<FirebaseUser | null>(null);

  useEffect(() => {
    return onAuthStateChanged(auth, (u) => {
      setFbUser(u);
      setIsLoaded(true);
      rememberSignedIn(Boolean(u));
    });
  }, [auth]);

  const getToken = useCallback(async () => {
    if (!auth.currentUser) return null;
    return auth.currentUser.getIdToken();
  }, [auth]);

  const signOut = useCallback(async () => {
    await firebaseSignOut(auth);
  }, [auth]);

  const signInWithEmail = useCallback(async (email: string, password: string) => {
    await signInWithEmailAndPassword(auth, email.trim(), password);
  }, [auth]);

  const signUpWithEmail = useCallback(async (email: string, password: string) => {
    await createUserWithEmailAndPassword(auth, email.trim(), password);
  }, [auth]);

  const signInWithGoogle = useCallback(async () => {
    const provider = new GoogleAuthProvider();
    await signInWithPopup(auth, provider);
  }, [auth]);

  const resetPassword = useCallback(async (email: string) => {
    await sendPasswordResetEmail(auth, email.trim());
  }, [auth]);

  const value: AuthState = useMemo(
    () => ({
      isLoaded,
      isSignedIn: fbUser !== null,
      user: fbUser
        ? {
            uid: fbUser.uid,
            displayName: fbUser.displayName,
            email: fbUser.email,
            photoURL: fbUser.photoURL,
          }
        : null,
      getToken,
      signOut,
      signInWithEmail,
      signUpWithEmail,
      signInWithGoogle,
      resetPassword,
    }),
    [
      isLoaded,
      fbUser,
      getToken,
      signOut,
      signInWithEmail,
      signUpWithEmail,
      signInWithGoogle,
      resetPassword,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useFirebaseAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useFirebaseAuth must be used inside FirebaseAuthProvider");
  }
  return ctx;
}

function friendlyAuthError(err: unknown): string {
  const code = typeof err === "object" && err !== null && "code" in err
    ? String((err as { code: unknown }).code)
    : "";
  switch (code) {
    case "auth/invalid-email":
      return "Enter a valid email address.";
    case "auth/user-disabled":
      return "This account has been disabled.";
    case "auth/user-not-found":
    case "auth/wrong-password":
    case "auth/invalid-credential":
      return "Incorrect email or password.";
    case "auth/email-already-in-use":
      return "An account with this email already exists. Try signing in instead.";
    case "auth/weak-password":
      return `Choose a password with at least ${PASSWORD_MIN} characters.`;
    case "auth/too-many-requests":
      return "Too many attempts. Wait a moment and try again.";
    case "auth/popup-closed-by-user":
    case "auth/cancelled-popup-request":
      return "Google sign-in was closed before it finished. Try again, or use your email.";
    case "auth/popup-blocked":
      return "Your browser blocked the Google window. Allow pop-ups for this site, or use your email.";
    case "auth/network-request-failed":
      return "Can't reach the sign-in service. Check your connection and try again.";
    default:
      return "Could not sign in. Please try again.";
  }
}

// Firebase's own minimum; said up front when creating an account (manual test S4).
const PASSWORD_MIN = 6;
const EMAIL_SHAPE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

type FieldErrors = { email?: string; password?: string };

// Checked here, in the app's own words, instead of the browser's "Please fill
// in this field" bubbles (manual test S3).
function checkFields(mode: "sign_in" | "sign_up", email: string, password: string): FieldErrors {
  const errors: FieldErrors = {};
  if (!email.trim()) errors.email = "Enter your email address.";
  else if (!EMAIL_SHAPE.test(email.trim())) errors.email = "Enter a valid email address, like name@example.com.";
  if (!password) errors.password = mode === "sign_up" ? "Choose a password." : "Enter your password.";
  else if (mode === "sign_up" && password.length < PASSWORD_MIN) {
    errors.password = `Use at least ${PASSWORD_MIN} characters.`;
  }
  return errors;
}

// Google's "G", drawn here so nothing is fetched from another site.
function GoogleLogo() {
  return (
    <svg className="auth-google-logo" width="18" height="18" viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
      <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
      <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
    </svg>
  );
}

export function FirebaseAuthModal({
  initialMode,
  onClose,
}: {
  initialMode: "sign_in" | "sign_up";
  onClose: () => void;
}) {
  const t = useT();
  const { signInWithEmail, signUpWithEmail, signInWithGoogle, resetPassword } = useFirebaseAuth();
  const [mode, setMode] = useState<"sign_in" | "sign_up">(initialMode);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState<"email" | "google" | "reset" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [notice, setNotice] = useState<string | null>(null);
  // Each Google attempt has a number; a cancelled one is ignored when it ends.
  const googleAttempt = useRef(0);
  const panel = useRef<HTMLDivElement | null>(null);
  const signUp = mode === "sign_up";

  useEffect(() => {
    const opener = typeof document !== "undefined" ? document.activeElement as HTMLElement | null : null;
    panel.current?.querySelector<HTMLElement>(".auth-google")?.focus();
    return () => opener?.focus?.();
  }, []);

  function clearMessages() {
    setError(null);
    setNotice(null);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    clearMessages();
    const errors = checkFields(mode, email, password);
    setFieldErrors(errors);
    if (errors.email || errors.password) {
      panel.current?.querySelector<HTMLElement>(errors.email ? "#auth-email" : "#auth-password")?.focus();
      return;
    }
    setBusy("email");
    try {
      if (signUp) {
        await signUpWithEmail(email, password);
      } else {
        await signInWithEmail(email, password);
      }
      onClose();
    } catch (err) {
      setError(friendlyAuthError(err));
    } finally {
      setBusy(null);
    }
  }

  async function onGoogle() {
    if (busy) return;
    clearMessages();
    setFieldErrors({});
    const attempt = ++googleAttempt.current;
    setBusy("google");
    try {
      await signInWithGoogle();
      if (attempt === googleAttempt.current) onClose();
    } catch (err) {
      if (attempt === googleAttempt.current) setError(friendlyAuthError(err));
    } finally {
      if (attempt === googleAttempt.current) setBusy(null);
    }
  }

  // The Google window can be left open, hidden or closed without Firebase
  // noticing for a while; nothing should stay stuck on it (manual test S1).
  function cancelGoogle() {
    googleAttempt.current += 1;
    setBusy(null);
  }

  async function onReset() {
    if (busy) return;
    if (!email.trim()) {
      setFieldErrors({ email: "Enter your email address first, then choose Forgot password." });
      panel.current?.querySelector<HTMLElement>("#auth-email")?.focus();
      return;
    }
    clearMessages();
    setFieldErrors({});
    setBusy("reset");
    try {
      await resetPassword(email);
      setNotice("If there's an account for this email, a link to reset the password is on its way.");
    } catch (err) {
      setError(friendlyAuthError(err));
    } finally {
      setBusy(null);
    }
  }

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === "Escape") { e.preventDefault(); onClose(); }
  }

  return (
    <>
      <div className="look-backdrop" aria-hidden="true" onClick={onClose} />
      <div
        ref={panel}
        className="look-dialog signin-dialog auth-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="firebase-auth-title"
        onKeyDown={onKeyDown}
      >
        <header className="look-head">
          <h2 id="firebase-auth-title">
            {signUp ? "Create your account" : t("common.signIn")}
          </h2>
          <button
            type="button"
            className="icon-btn dialog-close"
            aria-label={t("common.close")}
            onClick={onClose}
          >
            <X size={18} aria-hidden="true" />
          </button>
        </header>

        {busy === "google" ? (
          <div className="auth-waiting" role="status">
            <p>Finish signing in in the Google window. If you can't see it, it may be behind this one.</p>
            <button type="button" className="secondary" onClick={cancelGoogle}>Cancel</button>
          </div>
        ) : (
          <button
            type="button"
            className="secondary auth-google"
            onClick={() => void onGoogle()}
            disabled={busy !== null}
          >
            <GoogleLogo />
            Continue with Google
          </button>
        )}

        <div className="auth-divider" role="separator"><span>or</span></div>

        <form className="auth-form" noValidate onSubmit={(e) => void onSubmit(e)}>
          <div className="auth-field">
            <label htmlFor="auth-email">Email</label>
            <input
              id="auth-email"
              type="email"
              autoComplete="email"
              value={email}
              aria-invalid={fieldErrors.email ? true : undefined}
              aria-describedby={fieldErrors.email ? "auth-email-error" : undefined}
              onChange={(e) => { setEmail(e.target.value); setFieldErrors((f) => ({ ...f, email: undefined })); }}
              disabled={busy !== null}
            />
            {fieldErrors.email && <p id="auth-email-error" className="auth-field-error">{fieldErrors.email}</p>}
          </div>
          <div className="auth-field">
            <label htmlFor="auth-password">Password</label>
            <input
              id="auth-password"
              type="password"
              autoComplete={signUp ? "new-password" : "current-password"}
              value={password}
              aria-invalid={fieldErrors.password ? true : undefined}
              aria-describedby={[fieldErrors.password ? "auth-password-error" : "", signUp ? "auth-password-rules" : ""]
                .filter(Boolean).join(" ") || undefined}
              onChange={(e) => { setPassword(e.target.value); setFieldErrors((f) => ({ ...f, password: undefined })); }}
              disabled={busy !== null}
            />
            {fieldErrors.password && <p id="auth-password-error" className="auth-field-error">{fieldErrors.password}</p>}
            {signUp && <p id="auth-password-rules" className="auth-hint">At least {PASSWORD_MIN} characters.</p>}
          </div>
          {error && <p className="err" role="alert">{error}</p>}
          {notice && <p className="hint" role="status">{notice}</p>}
          <button type="submit" className="primary auth-submit" disabled={busy !== null}>
            {busy === "email" ? (signUp ? "Creating your account…" : "Signing in…")
              : signUp ? "Create account" : t("common.signIn")}
          </button>
          {signUp && (
            <p className="auth-terms">
              By creating an account you agree to the{" "}
              <a href="/terms-of-service/" target="_blank" rel="noopener">Terms of service</a> and{" "}
              <a href="/privacy-policy/" target="_blank" rel="noopener">Privacy policy</a>.
            </p>
          )}
        </form>

        <div className="auth-switch">
          <button
            type="button"
            className="link-btn"
            disabled={busy === "email" || busy === "reset"}
            onClick={() => {
              setMode(signUp ? "sign_in" : "sign_up");
              clearMessages();
              setFieldErrors({});
            }}
          >
            {signUp ? "Already have an account? Sign in" : "New here? Create an account"}
          </button>
          {!signUp && (
            <button type="button" className="link-btn" disabled={busy !== null} onClick={() => void onReset()}>
              Forgot password?
            </button>
          )}
        </div>
      </div>
    </>
  );
}

// Whether this browser was signed in last time: only a yes/no, nothing about the
// person. While Firebase re-checks the saved account on start-up (about a
// second), the app shows its own layout instead of a blank page.
const SIGNED_IN_KEY = "recourse.wasSignedIn";

function rememberSignedIn(signedIn: boolean): void {
  try {
    if (signedIn) localStorage.setItem(SIGNED_IN_KEY, "1");
    else localStorage.removeItem(SIGNED_IN_KEY);
  } catch {
    // Storage blocked: the plain loading view is shown instead.
  }
}

export function wasSignedIn(): boolean {
  try {
    return localStorage.getItem(SIGNED_IN_KEY) === "1";
  } catch {
    return false;
  }
}
