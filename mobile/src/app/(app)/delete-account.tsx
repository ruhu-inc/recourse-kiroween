// In-app Account Deletion flow (Requirements 14.1, 14.2, 11.1, 12.1).
//
// Explains what is deleted and what records may be retained under retention
// classes and data-request rules, requires explicit confirmation ("DELETE"),
// submits the deletion request with a stable client_request_id, unregisters
// any push device, clears all in-memory server data, and signs out.
import { useRef, useState } from "react";
import { KeyboardAvoidingView, Platform, ScrollView, View } from "react-native";
import { router, Stack } from "expo-router";
import { api, type AccountDeletionResponse } from "@recourse/core/api";
import { friendlyError } from "@recourse/core/errors";
import { Button, Card, ErrorText, Field, Heading, Txt } from "@/components/ui";
import { clearDocumentNames } from "@/lib/documentNames";
import { useFirebaseAuth } from "@/lib/firebaseAuth";
import { unregisterPushDevice } from "@/lib/pushNotifications";
import { queryClient } from "@/lib/session";
import { space } from "@/theme";

export const DELETE_CONFIRMATION_WORD = "DELETE";

export default function DeleteAccountScreen() {
  const { signOut } = useFirebaseAuth();
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<AccountDeletionResponse | null>(null);
  // Fixed once per deletion attempt so retries reuse the same idempotency key.
  const requestIdRef = useRef<string | null>(null);

  const canSubmit = confirmation.trim().toUpperCase() === DELETE_CONFIRMATION_WORD && !busy;

  async function submitDeletion() {
    if (!canSubmit) return;
    setBusy(true);
    setError("");
    try {
      requestIdRef.current ??= `del_${crypto.randomUUID()}`;
      const res = await api.requestAccountDeletion({
        client_request_id: requestIdRef.current,
        confirmation: DELETE_CONFIRMATION_WORD,
      });
      await unregisterPushDevice();
      clearDocumentNames();
      queryClient.clear();
      setResult(res);
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setBusy(false);
    }
  }

  async function finishAndSignOut() {
    setBusy(true);
    try {
      await signOut();
    } catch {
      // Cache is already cleared; proceed to sign-in screen.
    } finally {
      queryClient.clear();
      clearDocumentNames();
      setBusy(false);
      router.replace("/sign-in");
    }
  }

  return (
    <KeyboardAvoidingView
      style={{ flex: 1 }}
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      keyboardVerticalOffset={Platform.OS === "ios" ? 100 : 0}
    >
      <Stack.Screen options={{ title: "Delete Account" }} />
      <ScrollView
        contentContainerStyle={{ padding: space[4], gap: space[4], paddingBottom: space[12] }}
        keyboardShouldPersistTaps="handled"
      >
        {result ? (
          <Card>
            <Heading level={2}>Account Deletion Requested</Heading>
            <Txt tone="muted" size="sm">
              Your deletion request has been recorded. All matter data has been cleared from this device.
            </Txt>
            {result.retention_summary && result.retention_summary.length > 0 ? (
              <View style={{ gap: space[2] }}>
                <Heading level={3}>What Happens to Your Records</Heading>
                {result.retention_summary.map((item) => (
                  <View key={item.record_class} style={{ gap: 2 }}>
                    <Txt size="sm" weight="medium">
                      {`${item.record_class} · ${item.action === "deleted" ? "Deleted" : "Retained"}`}
                    </Txt>
                    <Txt size="xs" tone="muted">{item.reason}</Txt>
                  </View>
                ))}
              </View>
            ) : null}
            <Button
              label="Sign Out and Finish"
              busy={busy}
              onPress={() => void finishAndSignOut()}
            />
          </Card>
        ) : (
          <>
            <Card>
              <Heading level={2}>Delete Your Account</Heading>
              <Txt tone="muted" size="sm">
                This permanently requests deletion of your Recourse account and cannot be undone.
              </Txt>
              <View style={{ gap: space[1.5] }}>
                <Txt size="sm" weight="medium">What Is Deleted</Txt>
                <Txt size="sm" tone="muted">
                  • Your personal account profile, private handle, device tokens, and in-app memory.
                </Txt>
                <Txt size="sm" tone="muted">
                  • Your private matters, unshared facts, and uploaded documents subject to Recourse retention rules.
                </Txt>
              </View>
              <View style={{ gap: space[1.5] }}>
                <Txt size="sm" weight="medium">What May Be Retained and Why</Txt>
                <Txt size="sm" tone="muted">
                  • Minimal audit and legal-compliance records (such as billing records required by law or disclosure packages already delivered to a lawyer) are retained only as required by law and Recourse's retention policy.
                </Txt>
              </View>
            </Card>

            <Card>
              <Field
                label={`Type ${DELETE_CONFIRMATION_WORD} to Confirm`}
                value={confirmation}
                onChangeText={setConfirmation}
                autoCapitalize="characters"
                autoCorrect={false}
                placeholder={DELETE_CONFIRMATION_WORD}
                accessibilityLabel={`Type ${DELETE_CONFIRMATION_WORD} to confirm account deletion`}
              />
              {error ? <ErrorText>{error}</ErrorText> : null}
              <Button
                label={busy ? "Requesting Deletion…" : "Delete Account"}
                variant="danger"
                busy={busy}
                disabled={!canSubmit}
                accessibilityLabel="Confirm and delete account"
                onPress={() => void submitDeletion()}
              />
              <Button
                label="Cancel"
                variant="secondary"
                disabled={busy}
                onPress={() => router.back()}
              />
            </Card>
          </>
        )}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
