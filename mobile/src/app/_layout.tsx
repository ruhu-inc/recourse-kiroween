import "@/polyfills";

import { useEffect } from "react";
import { AppState, Platform, View } from "react-native";
import { Stack } from "expo-router";
import { StatusBar } from "expo-status-bar";
import * as SplashScreen from "expo-splash-screen";
import { ClerkProvider } from "@clerk/expo";
import { tokenCache } from "@clerk/expo/token-cache";
import { focusManager, QueryClientProvider } from "@tanstack/react-query";
import { useFonts } from "expo-font";
import { Inter_400Regular, Inter_500Medium, Inter_600SemiBold } from "@expo-google-fonts/inter";
import {
  SourceSerif4_400Regular, SourceSerif4_400Regular_Italic, SourceSerif4_600SemiBold,
} from "@expo-google-fonts/source-serif-4";
import { JetBrainsMono_400Regular } from "@expo-google-fonts/jetbrains-mono";
import { setApiBaseUrl } from "@recourse/core/api";
import { API_BASE_URL, CLERK_PUBLISHABLE_KEY, missingConfig } from "@/config";
import { ApiSession, queryClient } from "@/lib/session";
import { PrivacyCover } from "@/components/PrivacyCover";
import { Heading, Txt } from "@/components/ui";
import { space, usePalette } from "@/theme";

void SplashScreen.preventAutoHideAsync();
setApiBaseUrl(API_BASE_URL);

// Queries refetch when the app comes back to the foreground (the device's
// version of a browser tab becoming visible again).
focusManager.setEventListener((onFocus) => {
  if (Platform.OS === "web") return undefined;
  const sub = AppState.addEventListener("change", (state) => onFocus(state === "active"));
  return () => sub.remove();
});

export default function RootLayout() {
  const c = usePalette();
  const [fontsLoaded, fontError] = useFonts({
    Inter_400Regular, Inter_500Medium, Inter_600SemiBold,
    SourceSerif4_400Regular, SourceSerif4_400Regular_Italic, SourceSerif4_600SemiBold,
    JetBrainsMono_400Regular,
  });
  const ready = fontsLoaded || !!fontError;
  useEffect(() => { if (ready) void SplashScreen.hideAsync(); }, [ready]);
  if (!ready) return null;

  const missing = missingConfig();
  if (missing.length) {
    // No development or fake-token fallback: say what is missing and stop.
    return (
      <View style={{ flex: 1, backgroundColor: c.bg, padding: space[6], justifyContent: "center", gap: space[3] }}>
        <Heading>Recourse Isn't Set Up</Heading>
        <Txt tone="muted">
          This build has no {missing.join(" or ")}. Sign-in is unavailable and the app sends no requests.
          Copy mobile/.env.example to .env.local, fill it in, and rebuild.
        </Txt>
      </View>
    );
  }

  return (
    <ClerkProvider publishableKey={CLERK_PUBLISHABLE_KEY} tokenCache={tokenCache}>
      <QueryClientProvider client={queryClient}>
        <ApiSession />
        <StatusBar style="auto" />
        <Stack screenOptions={{
          headerShown: false,
          contentStyle: { backgroundColor: c.bg },
        }} />
        <PrivacyCover />
      </QueryClientProvider>
    </ClerkProvider>
  );
}
