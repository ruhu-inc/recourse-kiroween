// App-switcher privacy cover (Requirement 12.3).
//
// Whenever the app leaves the active foreground (inactive / background), covers
// the viewport with an opaque monochrome screen so no matter content appears
// in the iOS or Android app-switcher snapshot.
import { useEffect, useState } from "react";
import { AppState, StyleSheet, View, type AppStateStatus } from "react-native";
import { Txt } from "./ui";
import { usePalette } from "@/theme";

export function PrivacyCover({ forceVisible }: { forceVisible?: boolean }) {
  const c = usePalette();
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    const onChange = (next: AppStateStatus) => {
      setHidden(next !== "active");
    };
    const sub = AppState.addEventListener("change", onChange);
    return () => sub.remove();
  }, []);

  if (!forceVisible && !hidden) return null;

  return (
    <View
      testID="privacy-cover"
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
      style={[StyleSheet.absoluteFill, styles.cover, { backgroundColor: c.bg }]}
    >
      <Txt weight="semibold" size="xl">Recourse</Txt>
    </View>
  );
}

const styles = StyleSheet.create({
  cover: {
    zIndex: 9999,
    alignItems: "center",
    justifyContent: "center",
  },
});
