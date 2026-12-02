// Shown if an account requires an additional web-only setup step before
// entering the app.
import { useState } from "react";
import { View } from "react-native";
import { useFirebaseAuth } from "@/lib/firebaseAuth";
import { queryClient } from "@/lib/session";
import { Button, ErrorText, Heading, Txt } from "./ui";
import { space, usePalette } from "@/theme";

const TASK_WORDS: Record<string, string> = {
  "reset-password": "set a new password",
};

export function PendingAccountTask({ taskKey }: { taskKey: string }) {
  const c = usePalette();
  const { signOut } = useFirebaseAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const step = TASK_WORDS[taskKey] ?? "finish one more step";

  async function leave() {
    setBusy(true); setError("");
    try { await signOut(); queryClient.clear(); }
    catch { setError("Couldn't sign out. Check your connection and try again."); }
    finally { setBusy(false); }
  }

  return (
    <View style={{ flex: 1, backgroundColor: c.bg, padding: space[6], justifyContent: "center", gap: space[4] }}>
      <Heading>Finish Setting Up on the Web</Heading>
      <Txt tone="muted">
        {`Your account is created, but Recourse needs you to ${step} before you can use it. The app can't do that yet. Sign in on the web to finish, then come back.`}
      </Txt>
      {error ? <ErrorText>{error}</ErrorText> : null}
      <Button label="Sign Out" variant="secondary" busy={busy} onPress={() => void leave()} />
    </View>
  );
}
