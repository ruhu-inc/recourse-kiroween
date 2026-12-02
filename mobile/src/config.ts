// Build-time settings (EXPO_PUBLIC_*, see .env.example). Each must be read
// as a literal process.env.EXPO_PUBLIC_X so Expo can inline it.
export const API_BASE_URL = (process.env.EXPO_PUBLIC_API_BASE_URL ?? "").trim();
export const FIREBASE_API_KEY = (process.env.EXPO_PUBLIC_FIREBASE_API_KEY ?? "").trim();
export const FIREBASE_AUTH_DOMAIN = (process.env.EXPO_PUBLIC_FIREBASE_AUTH_DOMAIN ?? "").trim();
export const FIREBASE_PROJECT_ID = (process.env.EXPO_PUBLIC_FIREBASE_PROJECT_ID ?? "").trim();
export const FIREBASE_APP_ID = (process.env.EXPO_PUBLIC_FIREBASE_APP_ID ?? "").trim();

export const FIREBASE_CONFIG = {
  apiKey: FIREBASE_API_KEY,
  authDomain: FIREBASE_AUTH_DOMAIN || `${FIREBASE_PROJECT_ID}.firebaseapp.com`,
  projectId: FIREBASE_PROJECT_ID,
  ...(FIREBASE_APP_ID ? { appId: FIREBASE_APP_ID } : {}),
};

/** What is missing before the app can sign anyone in, in plain words. */
export function missingConfig(): string[] {
  const missing: string[] = [];
  if (!API_BASE_URL) missing.push("EXPO_PUBLIC_API_BASE_URL");
  if (!FIREBASE_API_KEY) missing.push("EXPO_PUBLIC_FIREBASE_API_KEY");
  if (!FIREBASE_PROJECT_ID) missing.push("EXPO_PUBLIC_FIREBASE_PROJECT_ID");
  return missing;
}
