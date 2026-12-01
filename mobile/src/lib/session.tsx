// The signed-in session, as the shared API client sees it.
//
// Privacy (personal-agent Requirement 24, mobile plan section 6): server data
// is held in memory only. The query cache is never persisted, and it is
// cleared the moment the person signs out, so nothing about their matters
// stays on the device. Clerk keeps its session token in the Keychain or
// Keystore (expo-secure-store).
import { useEffect, useRef } from "react";
import { useAuth } from "@clerk/expo";
import { QueryClient } from "@tanstack/react-query";
import { setTokenProvider } from "@recourse/core/api";
import { clearDocumentNames } from "./documentNames";
import { registerPushDevice, unregisterPushDevice } from "./pushNotifications";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // A 4xx will not fix itself on retry; a dropped connection might.
      retry: (count, error) => {
        const status = (error as { status?: unknown } | null)?.status;
        return count < 2 && !(typeof status === "number" && status >= 400 && status < 500);
      },
      staleTime: 10_000,
    },
  },
});

export function ApiSession() {
  const { isLoaded, isSignedIn, getToken } = useAuth();
  const getTokenRef = useRef(getToken);
  getTokenRef.current = getToken;
  const wasSignedIn = useRef(false);

  useEffect(() => {
    setTokenProvider(() => getTokenRef.current());
    return () => setTokenProvider(null);
  }, []);

  useEffect(() => {
    if (!isLoaded) return;
    if (isSignedIn && !wasSignedIn.current) {
      // No-op when push project id or native notifications module is not configured.
      void registerPushDevice();
    }
    if (wasSignedIn.current && !isSignedIn) {
      void unregisterPushDevice();
      clearDocumentNames();
      queryClient.clear();
    }
    wasSignedIn.current = !!isSignedIn;
  }, [isLoaded, isSignedIn]);

  return null;
}
