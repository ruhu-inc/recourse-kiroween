// Firebase Authentication provider and hooks for the Recourse mobile app.
// Shares the same Firebase project (FIREBASE_PROJECT_ID) as the web app and API.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { initializeApp, getApps, getApp, type FirebaseOptions } from "firebase/app";
import {
  createUserWithEmailAndPassword,
  getAuth,
  onIdTokenChanged,
  sendPasswordResetEmail,
  signInWithEmailAndPassword,
  signOut as firebaseSignOut,
  type Auth,
  type User,
} from "firebase/auth";

export interface FirebaseAuthUser {
  uid: string;
  email: string | null;
  displayName: string | null;
}

export interface FirebaseAuthState {
  isLoaded: boolean;
  isSignedIn: boolean;
  status: "ready" | "error";
  user: FirebaseAuthUser | null;
  getToken: () => Promise<string | null>;
  signOut: () => Promise<void>;
  signInWithEmail: (email: string, password: string) => Promise<void>;
  signUpWithEmail: (email: string, password: string) => Promise<void>;
  sendPasswordReset: (email: string) => Promise<void>;
}

const defaultState: FirebaseAuthState = {
  isLoaded: false,
  isSignedIn: false,
  status: "ready",
  user: null,
  getToken: async () => null,
  signOut: async () => {},
  signInWithEmail: async () => {
    throw new Error("Firebase Auth is not initialised.");
  },
  signUpWithEmail: async () => {
    throw new Error("Firebase Auth is not initialised.");
  },
  sendPasswordReset: async () => {
    throw new Error("Firebase Auth is not initialised.");
  },
};

const FirebaseAuthContext = createContext<FirebaseAuthState>(defaultState);

export function useFirebaseAuth(): FirebaseAuthState {
  return useContext(FirebaseAuthContext);
}

function getOrInitAuth(config: FirebaseOptions): Auth {
  const app = getApps().length > 0 ? getApp() : initializeApp(config);
  return getAuth(app);
}

export function FirebaseAuthProvider({
  config,
  children,
}: {
  config: FirebaseOptions;
  children: ReactNode;
}) {
  const [authState, setAuthState] = useState<{ auth: Auth | null; status: "ready" | "error" }>(() => {
    try {
      return { auth: getOrInitAuth(config), status: "ready" };
    } catch {
      return { auth: null, status: "error" };
    }
  });
  const [isLoaded, setIsLoaded] = useState(authState.auth === null);
  const [rawUser, setRawUser] = useState<User | null>(null);

  useEffect(() => {
    if (!authState.auth) {
      setIsLoaded(true);
      return;
    }
    return onIdTokenChanged(
      authState.auth,
      (nextUser) => {
        setRawUser(nextUser);
        setIsLoaded(true);
      },
      () => {
        setAuthState((prev) => ({ ...prev, status: "error" }));
        setIsLoaded(true);
      },
    );
  }, [authState.auth]);

  const getToken = useCallback(async (): Promise<string | null> => {
    const current = authState.auth?.currentUser;
    if (!current) return null;
    try {
      return await current.getIdToken();
    } catch {
      return null;
    }
  }, [authState.auth]);

  const signOut = useCallback(async () => {
    if (!authState.auth) return;
    await firebaseSignOut(authState.auth);
  }, [authState.auth]);

  const signInWithEmail = useCallback(
    async (email: string, password: string) => {
      if (!authState.auth) throw new Error("Sign-in is not configured.");
      await signInWithEmailAndPassword(authState.auth, email.trim(), password);
    },
    [authState.auth],
  );

  const signUpWithEmail = useCallback(
    async (email: string, password: string) => {
      if (!authState.auth) throw new Error("Sign-in is not configured.");
      await createUserWithEmailAndPassword(authState.auth, email.trim(), password);
    },
    [authState.auth],
  );

  const sendPasswordReset = useCallback(
    async (email: string) => {
      if (!authState.auth) throw new Error("Sign-in is not configured.");
      await sendPasswordResetEmail(authState.auth, email.trim());
    },
    [authState.auth],
  );

  const user: FirebaseAuthUser | null = useMemo(
    () =>
      rawUser
        ? {
            uid: rawUser.uid,
            email: rawUser.email,
            displayName: rawUser.displayName,
          }
        : null,
    [rawUser],
  );

  const value = useMemo<FirebaseAuthState>(
    () => ({
      isLoaded,
      isSignedIn: user !== null,
      status: authState.status,
      user,
      getToken,
      signOut,
      signInWithEmail,
      signUpWithEmail,
      sendPasswordReset,
    }),
    [isLoaded, user, authState.status, getToken, signOut, signInWithEmail, signUpWithEmail, sendPasswordReset],
  );

  return <FirebaseAuthContext.Provider value={value}>{children}</FirebaseAuthContext.Provider>;
}
