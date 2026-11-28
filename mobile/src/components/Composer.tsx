// The message box: grows with the text, sends with the button. Attaching
// documents arrives in Phase 2.
import { Pressable, Text, TextInput, View } from "react-native";
import { font, radius, space, text, TOUCH, usePalette } from "@/theme";

export function Composer({ value, onChange, onSend, placeholder, busy, label = "Message your agent" }: {
  value: string;
  onChange: (text: string) => void;
  onSend: () => void;
  placeholder: string;
  busy?: boolean;
  label?: string;
}) {
  const c = usePalette();
  const canSend = !!value.trim() && !busy;
  return (
    <View style={{
      flexDirection: "row", alignItems: "flex-end", gap: space[2],
      borderWidth: 1, borderColor: c.borderStrong, borderRadius: radius.xl, backgroundColor: c.field,
      paddingLeft: space[4], paddingRight: space[1.5], paddingVertical: space[1.5],
    }}>
      <TextInput
        accessibilityLabel={label}
        value={value}
        onChangeText={onChange}
        placeholder={placeholder}
        placeholderTextColor={c.textSubtle}
        multiline
        maxLength={8000}
        style={{
          flex: 1, maxHeight: 160, minHeight: TOUCH - space[3], paddingTop: space[2], paddingBottom: space[2],
          color: c.text, fontFamily: font.sans, fontSize: text.lg,
        }}
      />
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Send"
        accessibilityState={{ disabled: !canSend, busy: !!busy }}
        disabled={!canSend}
        onPress={onSend}
        style={({ pressed }) => ({
          width: TOUCH - 4, height: TOUCH - 4, borderRadius: radius.full, alignItems: "center", justifyContent: "center",
          backgroundColor: canSend ? c.primary : c.surfaceSunken, opacity: pressed ? 0.75 : 1,
        })}>
        <Text style={{ color: canSend ? c.onPrimary : c.textSubtle, fontSize: 20, fontFamily: font.sansSemibold }}>↑</Text>
      </Pressable>
    </View>
  );
}
