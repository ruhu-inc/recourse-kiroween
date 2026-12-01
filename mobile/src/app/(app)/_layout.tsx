// Everything here needs a signed-in account. Signed-out visitors go to sign in.
import { Redirect, Stack } from "expo-router";
import { useAuth, useClerk, useSession } from "@clerk/expo";
import { PendingAccountTask } from "@/components/PendingAccountTask";
import { SignInUnavailable } from "@/components/SignInUnavailable";
import { Loading } from "@/components/ui";
import { font, usePalette } from "@/theme";

export default function SignedInLayout() {
  const c = usePalette();
  const { isLoaded, isSignedIn } = useAuth();
  const { status } = useClerk();
  const { session } = useSession();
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
      <Stack.Screen name="notifications" options={{ title: "Notifications" }} />
      <Stack.Screen name="memory" options={{ title: "Memory" }} />
      <Stack.Screen name="account" options={{ title: "Account" }} />
    </Stack>
  );
}
