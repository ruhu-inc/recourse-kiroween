// Firebase Auth sign-in errors, read defensively and translated to plain copy.
type FirebaseErrorLike = {
  code?: string;
  message?: string;
};

export function authErrorCode(error: unknown): string | null {
  if (!error || typeof error !== "object") return null;
  const code = (error as FirebaseErrorLike).code;
  return typeof code === "string" && code.length > 0 ? code : null;
}

export function authErrorMessage(error: unknown): string {
  switch (authErrorCode(error)) {
    case "auth/invalid-email":
      return "Enter a valid email address.";
    case "auth/invalid-credential":
    case "auth/wrong-password":
    case "auth/user-not-found":
      return "Email or password didn't match. Check them and try again.";
    case "auth/email-already-in-use":
      return "An account with this email already exists. Try signing in instead.";
    case "auth/weak-password":
      return "Choose a password with at least 6 characters.";
    case "auth/too-many-requests":
      return "Too many tries. Wait a moment and try again.";
    case "auth/network-request-failed":
      return "Couldn't reach the sign-in service. Check your connection and try again.";
    case "auth/user-disabled":
      return "This account has been disabled.";
    default: {
      const msg = error && typeof error === "object" ? (error as FirebaseErrorLike).message : undefined;
      return typeof msg === "string" && msg.length > 0 ? msg : "That didn't work. Try again.";
    }
  }
}
