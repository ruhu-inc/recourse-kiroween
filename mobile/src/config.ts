// Build-time settings (EXPO_PUBLIC_*, see .env.example). Each must be read
// as a literal process.env.EXPO_PUBLIC_X so Expo can inline it.
export const API_BASE_URL = (process.env.EXPO_PUBLIC_API_BASE_URL ?? "").trim();
export const CLERK_PUBLISHABLE_KEY = (process.env.EXPO_PUBLIC_CLERK_PUBLISHABLE_KEY ?? "").trim();

/** What is missing before the app can sign anyone in, in plain words. */
export function missingConfig(): string[] {
  const missing: string[] = [];
  if (!API_BASE_URL) missing.push("EXPO_PUBLIC_API_BASE_URL");
  if (!CLERK_PUBLISHABLE_KEY) missing.push("EXPO_PUBLIC_CLERK_PUBLISHABLE_KEY");
  return missing;
}
