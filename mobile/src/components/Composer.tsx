// The message box. Empty, it is one row: the prompt and the send button. Once
// you type, it opens into a card with the text across the full width and the
// send button on a row below, and it grows with the text up to a limit, then
// scrolls. A hairline border and a soft shadow, as on ChatGPT's iOS app.
// Attaching documents arrives in Phase 2.
import { Pressable, TextInput, View } from "react-native";
import { ArrowUp } from "lucide-react-native";
import { font, radius, space, text, TOUCH, usePalette } from "@/theme";

const SEND = TOUCH - space[2];
const MAX_TEXT_HEIGHT = 200;

export function Composer({ value, onChange, onSend, placeholder, busy, label = "Message your agent" }: {
  value: string;
  onChange: (text: string) => void;
  onSend: () => void;
  placeholder: string;
  busy?: boolean;
  label?: string;
}) {
  const c = usePalette();
  const open = value.length > 0;
  const canSend = !!value.trim() && !busy;
  // One tree in both states, so the text field keeps focus as the box opens.
  return (
    <View style={{
      flexDirection: open ? "column" : "row", alignItems: open ? "stretch" : "center", gap: open ? space[1] : space[2],
      borderWidth: 1, borderColor: c.border, borderRadius: radius.xl, backgroundColor: c.field,
      paddingLeft: space[4], paddingRight: space[1.5], paddingTop: open ? space[2] : space[1.5], paddingBottom: space[1.5],
      shadowColor: c.text, shadowOpacity: 0.06, shadowRadius: 12, shadowOffset: { width: 0, height: 2 }, elevation: 2,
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
          flex: open ? undefined : 1, maxHeight: MAX_TEXT_HEIGHT, minHeight: open ? undefined : SEND,
          paddingTop: open ? space[1] : space[2], paddingBottom: open ? space[1] : space[2], paddingRight: open ? space[2] : 0,
          color: c.text, fontFamily: font.sans, fontSize: text.base, lineHeight: text.base * 1.45,
        }}
      />
      <View style={{ flexDirection: "row", justifyContent: "flex-end" }}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Send"
          accessibilityState={{ disabled: !canSend, busy: !!busy }}
          disabled={!canSend}
          onPress={onSend}
          style={({ pressed }) => ({
            width: SEND, height: SEND, borderRadius: radius.full, alignItems: "center", justifyContent: "center",
            backgroundColor: canSend ? c.primary : c.surfaceSunken, opacity: pressed ? 0.75 : 1,
          })}>
          <ArrowUp size={20} strokeWidth={2.25} color={canSend ? c.onPrimary : c.textSubtle} />
        </Pressable>
      </View>
    </View>
  );
}
