// Your account: your own private handle (D54), who is signed in, and signing
// out. Deleting the account in the app (an App Store requirement) waits on
// owner decisions; see the mobile plan.
import { useCallback, useState } from "react";
import { KeyboardAvoidingView, Platform, ScrollView, View } from "react-native";
import { router } from "expo-router";
import { useAuth, useUser } from "@clerk/expo";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@recourse/core/api";
import { friendlyError } from "@recourse/core/errors";
import { normalizeHandle, renameDate } from "@recourse/core/handles";
import { HandleInput, type HandleStatus } from "@/components/HandleInput";
import { Button, Card, ErrorText, Txt } from "@/components/ui";
import { keys, useAccount } from "@/lib/queries";
import { queryClient } from "@/lib/session";
import { font, space, text } from "@/theme";

export default function Account() {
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

  const email = user?.primaryEmailAddress?.emailAddress;
  return (
    <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}
      keyboardVerticalOffset={Platform.OS === "ios" ? 100 : 0}>
      <ScrollView contentContainerStyle={{ padding: space[4], gap: space[6] }} keyboardShouldPersistTaps="handled">
        <YourHandle />
        <View style={{ gap: space[3] }}>
          <Txt size="sm" weight="medium" tone="muted" accessibilityRole="header">Signed In</Txt>
          {email ? <Txt>{email}</Txt> : null}
          {error ? <ErrorText>{error}</ErrorText> : null}
          <Button label="Sign Out" variant="secondary" busy={busy} onPress={() => void leave()} />
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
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
