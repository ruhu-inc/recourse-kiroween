import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type FormEvent,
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
      return "Choose a password with at least 6 characters.";
    case "auth/too-many-requests":
      return "Too many attempts. Wait a moment and try again.";
    case "auth/popup-closed-by-user":
      return "Sign-in was cancelled.";
    default:
      return err instanceof Error ? err.message : "Could not sign in. Please try again.";
  }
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
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      if (mode === "sign_up") {
        await signUpWithEmail(email, password);
      } else {
        await signInWithEmail(email, password);
      }
      onClose();
    } catch (err) {
      setError(friendlyAuthError(err));
    } finally {
      setBusy(false);
    }
  }

  async function onGoogle() {
    if (busy) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      await signInWithGoogle();
      onClose();
    } catch (err) {
      setError(friendlyAuthError(err));
    } finally {
      setBusy(false);
    }
  }

  async function onReset() {
    if (busy) return;
    if (!email.trim()) {
      setError("Enter your email address first to reset your password.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await resetPassword(email);
      setNotice("Password reset link sent to your email.");
    } catch (err) {
      setError(friendlyAuthError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="look-backdrop" aria-hidden="true" onClick={onClose} />
      <div
        className="look-dialog signin-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="firebase-auth-title"
      >
        <header className="look-head">
          <h2 id="firebase-auth-title">
            {mode === "sign_up" ? "Create your account" : t("common.signIn")}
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

        <button
          type="button"
          className="secondary"
          style={{ width: "100%", marginBottom: "0.75rem" }}
          onClick={() => void onGoogle()}
          disabled={busy}
        >
          Continue with Google
        </button>

        <form onSubmit={(e) => void onSubmit(e)} style={{ display: "grid", gap: "0.6rem" }}>
          <label style={{ display: "grid", gap: "0.25rem" }}>
            <span>Email</span>
            <input
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              disabled={busy}
            />
          </label>
          <label style={{ display: "grid", gap: "0.25rem" }}>
            <span>Password</span>
            <input
              type="password"
              required
              minLength={6}
              autoComplete={mode === "sign_up" ? "new-password" : "current-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={busy}
            />
          </label>
          {error && <p className="err" role="alert">{error}</p>}
          {notice && <p className="hint" role="status">{notice}</p>}
          <button type="submit" className="primary" disabled={busy}>
            {busy ? "Working…" : mode === "sign_up" ? "Create account" : t("common.signIn")}
          </button>
        </form>

        <div style={{ display: "flex", justifyContent: "space-between", marginTop: "0.75rem", fontSize: "0.875rem" }}>
          <button
            type="button"
            className="link-btn"
            onClick={() => {
              setMode(mode === "sign_in" ? "sign_up" : "sign_in");
              setError(null);
              setNotice(null);
            }}
          >
            {mode === "sign_in" ? "Need an account? Sign up" : "Already have an account? Sign in"}
          </button>
          {mode === "sign_in" && (
            <button type="button" className="link-btn" onClick={() => void onReset()}>
              Forgot password?
            </button>
          )}
        </div>
      </div>
    </>
  );
}
