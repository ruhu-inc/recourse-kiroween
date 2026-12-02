// Shown when Firebase Auth could not start (no connection, or the sign-in service
// refused this build), instead of a spinner that never ends.
import { View } from "react-native";
import { Heading, Txt } from "./ui";
import { space, usePalette } from "@/theme";

export function SignInUnavailable() {
  const c = usePalette();
  return (
    <View accessibilityLiveRegion="polite"
      style={{ flex: 1, backgroundColor: c.bg, padding: space[6], justifyContent: "center", gap: space[3] }}>
      <Heading>Can't Reach Sign-In</Heading>
      <Txt tone="muted">
        Recourse couldn't start its sign-in service. Check your connection, then close and reopen the app. Nothing was sent.
      </Txt>
    </View>
  );
}
