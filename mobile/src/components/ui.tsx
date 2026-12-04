// Small building blocks in the web app's visual language: quiet greys, one
// black primary action, Title Case labels, 44pt touch targets. Buttons are
// pills, as in Grok and ChatGPT.
import { useRef, type ComponentRef, type ReactNode } from "react";
import {
  ActivityIndicator, Pressable, StyleSheet, Text, TextInput, View,
  type StyleProp, type TextInputProps, type TextProps, type TextStyle, type ViewStyle,
} from "react-native";
import { font, radius, space, text, TOUCH, usePalette } from "@/theme";

type Tone = "default" | "muted" | "subtle" | "danger" | "success" | "warning";

export function Txt({ tone = "default", size = "base", weight = "regular", style, ...rest }: TextProps & {
  tone?: Tone;
  size?: keyof typeof text;
  weight?: "regular" | "medium" | "semibold";
}) {
  const c = usePalette();
  const color = {
    default: c.text, muted: c.textMuted, subtle: c.textSubtle,
    danger: c.dangerText, success: c.successText, warning: c.warningText,
  }[tone];
  const family = weight === "semibold" ? font.sansSemibold : weight === "medium" ? font.sansMedium : font.sans;
  return <Text {...rest} style={[{ color, fontFamily: family, fontSize: text[size], lineHeight: text[size] * 1.45 }, style]} />;
}

export function Heading({ children, level = 1, style }: {
  children: ReactNode; level?: 1 | 2 | 3; style?: StyleProp<TextStyle>;
}) {
  const size = level === 1 ? text["2xl"] : level === 2 ? text.lg : text.base;
  const c = usePalette();
  return (
    <Text accessibilityRole="header"
      style={[{ color: c.text, fontFamily: font.sansSemibold, fontSize: size, lineHeight: size * 1.25 }, style]}>
      {children}
    </Text>
  );
}

export function Button({ label, onPress, variant = "primary", disabled, busy, accessibilityLabel, style, textStyle }: {
  label: string;
  onPress: () => void;
  variant?: "primary" | "secondary" | "link" | "danger";
  disabled?: boolean;
  busy?: boolean;
  accessibilityLabel?: string;
  style?: StyleProp<ViewStyle>;
  textStyle?: StyleProp<TextStyle>;
}) {
  const c = usePalette();
  const off = disabled || busy;
  const look = {
    primary: { bg: c.primary, fg: c.onPrimary, border: c.primary },
    secondary: { bg: c.surface, fg: c.text, border: c.border },
    danger: { bg: c.surface, fg: c.dangerText, border: c.dangerBorder },
    link: { bg: "transparent", fg: c.text, border: "transparent" },
  }[variant];
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ disabled: !!off, busy: !!busy }}
      disabled={off}
      onPress={onPress}
      hitSlop={variant === "link" ? 8 : undefined}
      style={({ pressed }) => [
        styles.button,
        variant === "link" && styles.link,
        { backgroundColor: look.bg, borderColor: look.border, opacity: off ? 0.5 : pressed ? 0.75 : 1 },
        style,
      ]}>
      {busy && <ActivityIndicator size="small" color={look.fg} style={{ marginRight: space[2] }} />}
      <Text style={[{
        color: look.fg, fontFamily: font.sansMedium, fontSize: text.base,
        textDecorationLine: variant === "link" ? "underline" : "none",
      }, textStyle]}>{label}</Text>
    </Pressable>
  );
}

export function Field({ label, style, ...rest }: TextInputProps & { label?: string }) {
  const c = usePalette();
  const input = (
    <TextInput
      placeholderTextColor={c.textSubtle}
      {...rest}
      accessibilityLabel={rest.accessibilityLabel ?? label}
      style={[{
        minHeight: TOUCH, borderWidth: 1, borderColor: c.border, borderRadius: radius.lg,
        paddingHorizontal: space[3], paddingVertical: space[2], color: c.text, backgroundColor: c.field,
        fontFamily: font.sans, fontSize: text.base,
      }, style]}
    />
  );
  if (!label) return input;
  return (
    <View style={{ gap: space[1.5] }}>
      <Txt size="sm" weight="medium" tone="muted">{label}</Txt>
      {input}
    </View>
  );
}

// A field whose label sits inside the box: the placeholder when empty, a small
// line above the text once filled. Used on the sign-in screens.
export function InlineField({ label, value, style, ...rest }: TextInputProps & { label: string; value: string }) {
  const c = usePalette();
  const input = useRef<ComponentRef<typeof TextInput>>(null);
  const filled = value.length > 0;
  return (
    <Pressable accessible={false} onPress={() => input.current?.focus()}
      style={[{
        height: INLINE_FIELD, justifyContent: "center", paddingHorizontal: space[4],
        borderWidth: 1, borderColor: c.border, borderRadius: radius.lg, backgroundColor: c.field,
      }, style]}>
      {filled ? <Txt size="xs" tone="muted" importantForAccessibility="no">{label}</Txt> : null}
      <TextInput
        ref={input}
        placeholder={label}
        placeholderTextColor={c.textSubtle}
        {...rest}
        value={value}
        accessibilityLabel={rest.accessibilityLabel ?? label}
        style={{ color: c.text, fontFamily: font.sans, fontSize: text.base, padding: 0 }}
      />
    </Pressable>
  );
}

export const INLINE_FIELD = 56;

export function Card({ children, style, tone = "default" }: {
  children: ReactNode; style?: StyleProp<ViewStyle>; tone?: "default" | "sunken" | "warning";
}) {
  const c = usePalette();
  const look = {
    default: { bg: c.surfaceRaised, border: c.border },
    sunken: { bg: c.surfaceSunken, border: c.border },
    warning: { bg: c.warningBg, border: c.warningBorder },
  }[tone];
  return (
    <View style={[{
      backgroundColor: look.bg, borderColor: look.border, borderWidth: 1, borderRadius: radius.lg,
      padding: space[4], gap: space[3],
    }, style]}>
      {children}
    </View>
  );
}

export function ErrorText({ children }: { children: ReactNode }) {
  return <Txt tone="danger" accessibilityRole="alert">{children}</Txt>;
}

export function Loading({ label }: { label: string }) {
  const c = usePalette();
  return (
    <View style={styles.center} accessible accessibilityLabel={label}>
      <ActivityIndicator color={c.textMuted} />
    </View>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <View style={{ paddingVertical: space[8], gap: space[2], alignItems: "center" }}>
      <Txt weight="semibold" size="lg" style={{ textAlign: "center" }}>{title}</Txt>
      {children ? <Txt tone="muted" style={{ textAlign: "center" }}>{children}</Txt> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  button: {
    minHeight: TOUCH, paddingHorizontal: space[5], borderRadius: radius.full, borderWidth: 1,
    flexDirection: "row", alignItems: "center", justifyContent: "center",
  },
  link: { paddingHorizontal: 0, minHeight: 0, alignSelf: "flex-start" },
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: space[6] },
});
