// Your account: who is signed in, your own private handle (D54), the legal
// pages and app version, and signing out. Deleting the account in the app (an
// App Store requirement) waits on owner decisions; see the mobile plan.
import { useCallback, useState } from "react";
import { Alert, KeyboardAvoidingView, Platform, Pressable, ScrollView, View } from "react-native";
import Constants from "expo-constants";
import { router } from "expo-router";
import { useAuth, useUser } from "@clerk/expo";
import { useQueryClient } from "@tanstack/react-query";
import { ExternalLink, FileText, Info, ShieldCheck, UserRound, type LucideIcon } from "lucide-react-native";
import { api } from "@recourse/core/api";
import { friendlyError } from "@recourse/core/errors";
import { normalizeHandle, renameDate } from "@recourse/core/handles";
import { HandleInput, type HandleStatus } from "@/components/HandleInput";
import { Button, Card, ErrorText, Txt } from "@/components/ui";
import { openLegalPage } from "@/lib/legal";
import { keys, useAccount } from "@/lib/queries";
import { queryClient } from "@/lib/session";
import { font, space, text, TOUCH, usePalette } from "@/theme";

export default function Account() {
  const c = usePalette();
  const { signOut } = useAuth();
  const { user } = useUser();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function leave() {
    setBusy(true); setError("");
    try {
      await signOut();
      // Nothing about your matters stays on the device after signing out.
      queryClient.clear();
      router.replace("/sign-in");
    } catch {
      setError("Couldn't sign out. Check your connection and try again.");
    } finally {
      setBusy(false);
    }
  }

  // Not built yet: deleting needs owner decisions first (published agents and
  // firms, billing records, packages already shared with lawyers).
  function askToDelete() {
    Alert.alert("Delete Your Account", "You can't delete your account from the app yet.", [{ text: "OK" }]);
  }

  const email = user?.primaryEmailAddress?.emailAddress;
  const version = Constants.expoConfig?.version;
  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}
      keyboardVerticalOffset={Platform.OS === "ios" ? 100 : 0}>
      <ScrollView contentContainerStyle={{ padding: space[4], gap: space[6] }} keyboardShouldPersistTaps="handled">
        {email ? (
          <Card style={{ flexDirection: "row", alignItems: "center", gap: space[3] }}>
            <View style={{
              width: 40, height: 40, borderRadius: 20, backgroundColor: c.surfaceSelected,
              alignItems: "center", justifyContent: "center",
            }}>
              <UserRound size={20} color={c.text} />
            </View>
            <View style={{ flex: 1 }}>
              <Txt size="sm" tone="muted">Signed In</Txt>
              <Txt numberOfLines={1}>{email}</Txt>
            </View>
          </Card>
        ) : null}
        <YourHandle />
        <View style={{ gap: space[3] }}>
          <Txt size="sm" weight="medium" tone="muted" accessibilityRole="header">About</Txt>
          <Card style={{ padding: 0, gap: 0 }}>
            <Row icon={ShieldCheck} label="Privacy Policy" link onPress={() => openLegalPage("privacy-policy")} />
            <Row icon={FileText} label="Terms of Service" link onPress={() => openLegalPage("terms-of-service")} first={false} />
            {version ? <Row icon={Info} label="Version" value={version} first={false} /> : null}
          </Card>
        </View>
        <View style={{ gap: space[3] }}>
          {error ? <ErrorText>{error}</ErrorText> : null}
          <Button label="Sign Out" variant="secondary" busy={busy} onPress={() => void leave()} />
          <Pressable accessibilityRole="button" onPress={askToDelete}
            style={({ pressed }) => ({
              minHeight: TOUCH, alignItems: "center", justifyContent: "center", opacity: pressed ? 0.6 : 1,
            })}>
            <Txt tone="danger" weight="medium">Delete Account</Txt>
          </Pressable>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

// One line in a grouped list: a link that opens outside the app, or a value.
function Row({ icon: Icon, label, value, link, onPress, first = true }: {
  icon: LucideIcon; label: string; value?: string; link?: boolean; onPress?: () => void; first?: boolean;
}) {
  const c = usePalette();
  const inner = (
    <>
      <Icon size={20} color={c.text} />
      <Txt style={{ flex: 1 }}>{label}</Txt>
      {value ? <Txt tone="muted">{value}</Txt> : null}
      {link ? <ExternalLink size={16} color={c.textMuted} /> : null}
    </>
  );
  const look = {
    flexDirection: "row" as const, alignItems: "center" as const, gap: space[3], minHeight: TOUCH + 4,
    paddingHorizontal: space[4], borderTopWidth: first ? 0 : 1, borderTopColor: c.border,
  };
  if (!onPress) return <View style={look} accessible accessibilityLabel={`${label} ${value ?? ""}`}>{inner}</View>;
  return (
    <Pressable accessibilityRole="link" accessibilityLabel={label} onPress={onPress}
      style={({ pressed }) => [look, { backgroundColor: pressed ? c.surfaceHover : "transparent" }]}>
      {inner}
    </Pressable>
  );
}

// The handle, and changing it. After a change the next one waits 30 days; old
// handles stay the person's and they can switch back.
function YourHandle() {
  const client = useQueryClient();
  const account = useAccount();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const [status, setStatus] = useState<HandleStatus>("idle");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const onStatus = useCallback((s: HandleStatus) => setStatus(s), []);

  const handle = account.data?.handle ?? null;
  const lockedUntil = renameDate(account.data?.handle_rename_after);
  const next = normalizeHandle(value);
  const canSave = !saving && status !== "unavailable" && status !== "checking" && !!next && next !== handle;

  async function save() {
    if (!canSave) return;
    setSaving(true); setError("");
    try {
      const updated = await api.setAccountHandle(next);
      client.setQueryData(keys.account, updated);
      setEditing(false);
      setNotice(`Your handle is now @${updated.handle ?? next}.`);
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setSaving(false);
    }
  }

  // A server without person handles (or a guest) has none to show.
  if (account.isSuccess && !handle) return null;

  return (
    <View style={{ gap: space[3] }}>
      <Txt size="sm" weight="medium" tone="muted" accessibilityRole="header">Your Handle</Txt>
      <Card>
        {account.isPending ? <Txt tone="muted">Loading your handle…</Txt> : null}
        {account.error ? (
          <View style={{ gap: space[2] }}>
            <ErrorText>{friendlyError(account.error)}</ErrorText>
            <Button label="Try Again" variant="secondary" onPress={() => void account.refetch()} />
          </View>
        ) : null}
        {handle && !editing ? (
          <>
            <Txt accessibilityLabel={`Your handle is @${handle}`}
              style={{ fontFamily: font.mono, fontSize: text.lg, lineHeight: text.lg * 1.35 }}>{`@${handle}`}</Txt>
            <Txt tone="muted" size="sm">
              Only you can see it. Nobody can search for it or find you by it.
            </Txt>
            {notice ? <Txt tone="success" size="sm" accessibilityLiveRegion="polite">{notice}</Txt> : null}
            <Txt tone="muted" size="sm">
              {lockedUntil
                ? `You changed it recently. You can change it again on ${lockedUntil}.`
                : "After a change, the next one has to wait 30 days. Old handles stay yours, and you can switch back."}
            </Txt>
            {!lockedUntil ? (
              <Button label="Change Handle" variant="secondary"
                onPress={() => { setValue(handle); setError(""); setNotice(""); setEditing(true); }} />
            ) : null}
          </>
        ) : null}
        {handle && editing ? (
          <>
            <HandleInput value={value} onChange={setValue} current={handle} onStatus={onStatus} />
            <Txt tone="muted" size="sm">Once you save, you can't change it again for 30 days.</Txt>
            {error ? <ErrorText>{error}</ErrorText> : null}
            <View style={{ flexDirection: "row", gap: space[3] }}>
              <Button label="Save Handle" busy={saving} disabled={!canSave} onPress={() => void save()}
                style={{ flex: 1 }} />
              <Button label="Cancel" variant="secondary" onPress={() => { setEditing(false); setError(""); }}
                style={{ flex: 1 }} />
            </View>
          </>
        ) : null}
      </Card>
    </View>
  );
}
