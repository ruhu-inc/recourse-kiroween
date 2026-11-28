// Your account: who is signed in, and signing out. Deleting the account in the
// app (an App Store requirement) waits on owner decisions; see the mobile plan.
import { useState } from "react";
import { ScrollView } from "react-native";
import { router } from "expo-router";
import { useAuth, useUser } from "@clerk/expo";
import { Button, ErrorText, Txt } from "@/components/ui";
import { queryClient } from "@/lib/session";
import { space } from "@/theme";

export default function Account() {
  const { signOut } = useAuth();
  const { user } = useUser();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function leave() {
    setBusy(true); setError("");
    try {
      await signOut();
      // Nothing about your matters stays on the device after signing out.
      queryClient.clear();
      router.replace("/sign-in");
    } catch {
      setError("Couldn't sign out. Check your connection and try again.");
    } finally {
      setBusy(false);
    }
  }

  const email = user?.primaryEmailAddress?.emailAddress;
  return (
    <ScrollView contentContainerStyle={{ padding: space[4], gap: space[4] }}>
      {email ? <Txt tone="muted">{`Signed in as ${email}`}</Txt> : null}
      {error ? <ErrorText>{error}</ErrorText> : null}
      <Button label="Sign Out" variant="secondary" busy={busy} onPress={() => void leave()} />
    </ScrollView>
  );
}
