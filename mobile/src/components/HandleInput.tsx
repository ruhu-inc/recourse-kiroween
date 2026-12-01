// Typing a new handle for yourself (D54): a fixed "@", the format checked as
// you type, availability 300 ms after the last keystroke, and alternatives when
// it is taken. As on the web, a check that fails says so and leaves the
// decision to the server when saving: it never guesses.
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Pressable, TextInput, View } from "react-native";
import { Check, X } from "lucide-react-native";
import { api, type HandleCheck } from "@recourse/core/api";
import { handleFormatHint, HANDLE_MAX, normalizeHandle } from "@recourse/core/handles";
import { Txt } from "@/components/ui";
import { font, radius, space, text, usePalette } from "@/theme";

export type HandleStatus = "idle" | "checking" | "available" | "unavailable" | "unknown";

export function HandleInput({ value, onChange, current, onStatus, label = "New handle" }: {
  value: string;
  onChange: (value: string) => void;
  // The handle held now: shown as yours without asking.
  current: string;
  onStatus: (status: HandleStatus) => void;
  label?: string;
}) {
  const c = usePalette();
  const [result, setResult] = useState<HandleCheck | null>(null);
  const [status, setStatus] = useState<HandleStatus>("idle");
  const seq = useRef(0);
  const handle = normalizeHandle(value);
  const hint = value ? handleFormatHint(value) : null;

  useEffect(() => { onStatus(status); }, [status, onStatus]);

  useEffect(() => {
    const mine = ++seq.current;
    setResult(null);
    if (!handle || hint) { setStatus(hint ? "unavailable" : "idle"); return; }
    if (handle === current) { setStatus("available"); return; }
    setStatus("checking");
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api.checkHandle(handle, null, controller.signal, null, true)
        .then((r) => { if (mine === seq.current) { setResult(r); setStatus(r.available ? "available" : "unavailable"); } })
        .catch((e) => { if (mine === seq.current && (e as Error).name !== "AbortError") setStatus("unknown"); });
    }, 300);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [handle, hint, current]);

  const message = hint
    ?? (status === "checking" ? "Checking…"
      : status === "available" ? (handle === current ? "This is your handle now." : `@${handle} is available.`)
      : status === "unknown" ? "Couldn't check right now. We'll check again when you save."
      : result?.message ?? "Letters, numbers and single hyphens. Only you see it.");
  const tone = status === "available" ? "success" : status === "unavailable" ? "danger" : "muted";
  const border = status === "available" ? c.successBorder : status === "unavailable" ? c.dangerBorder : c.border;

  return (
    <View style={{ gap: space[1.5] }}>
      <Txt size="sm" weight="medium" tone="muted">{label}</Txt>
      <View style={{
        flexDirection: "row", alignItems: "center", gap: space[1], minHeight: 52,
        borderWidth: 1, borderColor: border, borderRadius: radius.lg, backgroundColor: c.field,
        paddingHorizontal: space[4],
      }}>
        <Txt tone="subtle" style={{ fontFamily: font.mono }} importantForAccessibility="no">@</Txt>
        <TextInput
          accessibilityLabel={label}
          accessibilityHint="Your handle, without the @"
          value={value}
          onChangeText={(t) => onChange(t.replace(/\s/g, "").toLowerCase())}
          autoCapitalize="none" autoCorrect={false} spellCheck={false} autoComplete="off"
          keyboardType="ascii-capable" returnKeyType="done" maxLength={HANDLE_MAX + 10}
          style={{ flex: 1, paddingVertical: space[3], color: c.text, fontFamily: font.mono, fontSize: text.base }}
        />
        <View style={{ width: 18, alignItems: "center" }} importantForAccessibility="no-hide-descendants">
          {status === "checking" ? <ActivityIndicator size="small" color={c.textMuted} /> : null}
          {status === "available" ? <Check size={18} color={c.successText} /> : null}
          {status === "unavailable" ? <X size={18} color={c.dangerText} /> : null}
        </View>
      </View>
      <Txt size="sm" tone={tone} accessibilityLiveRegion="polite">{message}</Txt>
      {result && !result.available && result.suggestions.length > 0 ? (
        <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: space[2] }}
          accessibilityLabel="Available alternatives">
          <Txt size="sm" tone="muted">Try</Txt>
          {result.suggestions.map((s) => (
            <Pressable key={s} accessibilityRole="button" accessibilityLabel={`Use @${s}`} onPress={() => onChange(s)}
              hitSlop={6}
              style={({ pressed }) => ({
                paddingHorizontal: space[3], paddingVertical: space[1.5], borderRadius: radius.full,
                borderWidth: 1, borderColor: c.border, backgroundColor: pressed ? c.surfaceHover : c.surface,
              })}>
              <Txt size="sm" style={{ fontFamily: font.mono }}>{`@${s}`}</Txt>
            </Pressable>
          ))}
        </View>
      ) : null}
    </View>
  );
}
