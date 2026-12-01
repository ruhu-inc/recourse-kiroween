// Everything here needs a signed-in account. Signed-out visitors go to sign in.
import { useEffect } from "react";
import * as Linking from "expo-linking";
import { Redirect, router, Stack } from "expo-router";
import { useAuth, useClerk, useSession } from "@clerk/expo";
import { PendingAccountTask } from "@/components/PendingAccountTask";
import { SignInUnavailable } from "@/components/SignInUnavailable";
import { Loading } from "@/components/ui";
import { resolveDeepLink } from "@/lib/deepLinks";
import { font, usePalette } from "@/theme";

export default function SignedInLayout() {
  const c = usePalette();
  const { isLoaded, isSignedIn } = useAuth();
  const { status } = useClerk();
  const { session } = useSession();

  // Deep links open their target route only after sign-in, matching routes.ts.
  useEffect(() => {
    if (!isSignedIn) return;
    const handleUrl = (url: string | null) => {
      if (!url) return;
      const resolved = resolveDeepLink(url);
      if (resolved && resolved.href !== "/") {
        router.push(resolved.href as never);
      }
    };
    const sub = Linking.addEventListener("url", (event) => handleUrl(event.url));
    return () => sub.remove();
  }, [isSignedIn]);

  if (status === "error") return <SignInUnavailable />;
  if (!isLoaded) return <Loading label="Loading your account" />;
  if (!isSignedIn && session?.currentTask) return <PendingAccountTask taskKey={session.currentTask.key} />;
  if (!isSignedIn) return <Redirect href="/sign-in" />;
  return (
    <Stack screenOptions={{
      headerStyle: { backgroundColor: c.bg },
      headerTintColor: c.text,
      headerTitleStyle: { fontFamily: font.sansSemibold },
      headerShadowVisible: false,
      headerBackButtonDisplayMode: "minimal",
      contentStyle: { backgroundColor: c.bg },
    }}>
      <Stack.Screen name="index" options={{ headerShown: false }} />
      <Stack.Screen name="m/[matterId]/index" options={{ title: "" }} />
      <Stack.Screen name="m/[matterId]/facts" options={{ title: "Matter Facts", presentation: "modal" }} />
      <Stack.Screen name="m/[matterId]/documents" options={{ title: "Documents" }} />
      <Stack.Screen name="m/[matterId]/documents/[documentId]" options={{ title: "Document" }} />
      <Stack.Screen name="m/[matterId]/contact" options={{ title: "Review What You'll Share" }} />
      <Stack.Screen name="lawyers" options={{ title: "Find a Lawyer" }} />
      <Stack.Screen name="lawyers/[agentId]" options={{ title: "Lawyer Profile" }} />
      <Stack.Screen name="notifications" options={{ title: "Notifications" }} />
      <Stack.Screen name="memory" options={{ title: "Memory" }} />
      <Stack.Screen name="account" options={{ title: "Account" }} />
      <Stack.Screen name="delete-account" options={{ title: "Delete Account" }} />
    </Stack>
  );
}
