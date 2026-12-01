// The side menu opened from the home screen's menu button: the places a
// person goes besides a new chat (notifications, memory), their chats, and
// their account at the foot. Built on React Native's Modal and Animated, so
// it needs no navigation library of its own.
import { useEffect, useRef, useState } from "react";
import { AccessibilityInfo, Animated, Modal, Pressable, ScrollView, useWindowDimensions, View } from "react-native";
import { router } from "expo-router";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { Bell, Brain, CircleUserRound, UserSearch, type LucideIcon } from "lucide-react-native";
import { friendlyError } from "@recourse/core/errors";
import { matterTitle, openedOn } from "@recourse/core/matters";
import { routePath } from "@recourse/core/routes";
import { Button, ErrorText, Txt } from "./ui";
import { useMatters } from "@/lib/queries";
import { radius, space, TOUCH, usePalette } from "@/theme";

const SLIDE_MS = 220;

// `current` is the chat on screen, when the menu is opened from one: picking it
// just closes the menu, and picking another replaces it rather than stacking.
export function SideMenu({ open, onClose, unread, current }: {
  open: boolean; onClose: () => void; unread: number; current?: string;
}) {
  const c = usePalette();
  const insets = useSafeAreaInsets();
  const { width: screen } = useWindowDimensions();
  const width = Math.min(Math.round(screen * 0.84), 340);
  const matters = useMatters();
  // Kept mounted until the slide-out finishes, then the Modal closes.
  const [shown, setShown] = useState(open);
  const [reduceMotion, setReduceMotion] = useState(false);
  const progress = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    void AccessibilityInfo.isReduceMotionEnabled().then(setReduceMotion).catch(() => {});
    const sub = AccessibilityInfo.addEventListener("reduceMotionChanged", setReduceMotion);
    return () => sub.remove();
  }, []);

  useEffect(() => {
    if (open) setShown(true);
    const duration = reduceMotion ? 0 : SLIDE_MS;
    Animated.timing(progress, { toValue: open ? 1 : 0, duration, useNativeDriver: true })
      .start(({ finished }) => { if (finished && !open) setShown(false); });
  }, [open, progress, reduceMotion]);

  function go(path: string) {
    onClose();
    router.push(path as never);
  }

  function openChat(matterId: string) {
    onClose();
    if (matterId === current) return;
    const path = routePath({ name: "matter", matterId }) as never;
    if (current) router.replace(path); else router.push(path);
  }

  return (
    <Modal visible={shown} transparent animationType="none" onRequestClose={onClose} statusBarTranslucent>
      <Animated.View style={{ position: "absolute", inset: 0, backgroundColor: c.scrim, opacity: progress }}>
        <Pressable accessibilityRole="button" accessibilityLabel="Close menu" onPress={onClose} style={{ flex: 1 }} />
      </Animated.View>
      <Animated.View accessibilityViewIsModal style={{
        position: "absolute", top: 0, bottom: 0, left: 0, width,
        backgroundColor: c.bg, borderRightWidth: 1, borderRightColor: c.border,
        paddingTop: insets.top, paddingBottom: insets.bottom,
        transform: [{ translateX: progress.interpolate({ inputRange: [0, 1], outputRange: [-width, 0] }) }],
      }}>
        <View style={{ height: TOUCH + space[2], justifyContent: "center", paddingHorizontal: space[4] }}>
          <Txt weight="semibold" size="lg">Recourse</Txt>
        </View>
        <ScrollView contentContainerStyle={{ paddingHorizontal: space[2], paddingBottom: space[4] }}>
          <MenuRow icon={UserSearch} label="Find a Lawyer" onPress={() => go("/lawyers")}
            accessibilityLabel="Find a lawyer" />
          <MenuRow icon={Bell} label="Notifications" onPress={() => go("/notifications")}
            accessibilityLabel={unread ? `Notifications, ${unread} unread` : "Notifications"}
            trailing={unread ? <Txt tone="muted" size="sm">{unread}</Txt> : null} />
          <MenuRow icon={Brain} label="Memory" onPress={() => go("/memory")}
            accessibilityLabel="Memory: what your agent remembers" />

          <Txt tone="muted" size="sm" weight="medium"
            style={{ paddingHorizontal: space[3], marginTop: space[5], marginBottom: space[1] }}>Chats</Txt>
          {matters.isPending ? <Txt tone="muted" style={{ paddingHorizontal: space[3] }}>Loading your chats…</Txt> : null}
          {matters.error ? (
            <View style={{ gap: space[2], paddingHorizontal: space[3] }}>
              <ErrorText>{friendlyError(matters.error)}</ErrorText>
              <Button label="Try again" variant="secondary" onPress={() => void matters.refetch()} />
            </View>
          ) : null}
          {matters.data && matters.data.length === 0 ? (
            <Txt tone="muted" style={{ paddingHorizontal: space[3] }}>Your conversations will appear here.</Txt>
          ) : null}
          {matters.data?.map((m) => (
            <Pressable key={m.id} accessibilityRole="button" accessibilityState={{ selected: m.id === current }}
              onPress={() => openChat(m.id)}
              style={({ pressed }) => ({
                paddingVertical: space[2], paddingHorizontal: space[3], borderRadius: radius.md, gap: 2,
                backgroundColor: pressed ? c.surfaceHover : m.id === current ? c.surfaceSelected : "transparent",
              })}>
              <Txt weight="medium" numberOfLines={1}>{matterTitle(m)}</Txt>
              <Txt tone="subtle" size="sm">{openedOn(m.created_at)}</Txt>
            </Pressable>
          ))}
        </ScrollView>
        <View style={{ borderTopWidth: 1, borderTopColor: c.border, paddingHorizontal: space[2], paddingTop: space[2] }}>
          <MenuRow icon={CircleUserRound} label="Account" onPress={() => go("/account")} />
        </View>
      </Animated.View>
    </Modal>
  );
}

function MenuRow({ icon: Icon, label, onPress, accessibilityLabel, trailing }: {
  icon: LucideIcon; label: string; onPress: () => void; accessibilityLabel?: string; trailing?: React.ReactNode;
}) {
  const c = usePalette();
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={accessibilityLabel ?? label} onPress={onPress}
      style={({ pressed }) => ({
        flexDirection: "row", alignItems: "center", gap: space[3], minHeight: TOUCH,
        paddingHorizontal: space[3], borderRadius: radius.md,
        backgroundColor: pressed ? c.surfaceHover : "transparent",
      })}>
      <Icon size={20} color={c.text} />
      <Txt weight="medium" style={{ flex: 1 }}>{label}</Txt>
      {trailing}
    </Pressable>
  );
}
