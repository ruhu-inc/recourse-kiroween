// A link to a part of Recourse the app does not have yet (lawyers, usage,
// the practice console): say so, and offer the way home.
import { View } from "react-native";
import { router } from "expo-router";
import { Button, Heading, Txt } from "@/components/ui";
import { space, usePalette } from "@/theme";

export default function NotFound() {
  const c = usePalette();
  return (
    <View style={{ flex: 1, backgroundColor: c.bg, padding: space[6], justifyContent: "center", gap: space[3] }}>
      <Heading>Not in the App Yet</Heading>
      <Txt tone="muted">This part of Recourse isn't in the app yet. You can use it on the web.</Txt>
      <Button label="Go Home" onPress={() => router.replace("/")} />
    </View>
  );
}
