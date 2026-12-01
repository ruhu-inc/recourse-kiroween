// A round, label-carrying icon button at the platform's touch size, with an
// optional dot for unread items. Used in the home and chat headers.
import type { ReactNode } from "react";
import { Pressable, View } from "react-native";
import { radius, TOUCH, usePalette } from "@/theme";

export function IconButton({ label, onPress, children, badge = 0 }: {
  label: string; onPress: () => void; children: ReactNode; badge?: number;
}) {
  const c = usePalette();
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress}
      style={({ pressed }) => ({
        width: TOUCH, height: TOUCH, alignItems: "center", justifyContent: "center",
        borderRadius: radius.full, backgroundColor: pressed ? c.surfaceHover : "transparent",
      })}>
      {children}
      {badge > 0 ? (
        <View style={{
          position: "absolute", top: 8, right: 8, width: 9, height: 9, borderRadius: 5,
          backgroundColor: c.text, borderWidth: 1.5, borderColor: c.bg,
        }} />
      ) : null}
    </Pressable>
  );
}
