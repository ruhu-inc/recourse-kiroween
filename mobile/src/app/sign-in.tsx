// Sign in or create an account with a one-time code sent by email, through
// the same Clerk instance as the web app. Sign in with Apple joins this screen
// when social sign-in is offered (App Store guideline 4.8), which needs the
// Apple developer account.
import { useState } from "react";
import { KeyboardAvoidingView, Linking, Platform, ScrollView, View } from "react-native";
import { Redirect, router } from "expo-router";
import { SafeAreaView } from "react-native-safe-area-context";
import { useAuth, useClerk, useSignIn, useSignUp } from "@clerk/expo";
import { SignInUnavailable } from "@/components/SignInUnavailable";
import { API_BASE_URL } from "@/config";
import { clerkErrorCode, clerkErrorMessage } from "@/lib/clerkErrors";
import { Button, ErrorText, Field, Heading, Txt } from "@/components/ui";
import { space, usePalette } from "@/theme";

type Step = { kind: "email" } | { kind: "code"; mode: "signIn" | "signUp"; email: string };

export default function SignIn() {
  const c = usePalette();
  const { isSignedIn } = useAuth();
  const { signIn } = useSignIn();
  const { signUp } = useSignUp();
  const [step, setStep] = useState<Step>({ kind: "email" });
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const { status } = useClerk();
  if (isSignedIn) return <Redirect href="/" />;
  if (status === "error") return <SignInUnavailable />;

  async function sendCode() {
    const address = email.trim();
    if (!address || busy) return;
    setBusy(true); setError("");
    try {
      const started = await signIn.create({ identifier: address });
      if (!started.error) {
        const sent = await signIn.emailCode.sendCode();
        if (sent.error) { setError(clerkErrorMessage(sent.error)); return; }
        setStep({ kind: "code", mode: "signIn", email: address });
        return;
      }
      if (clerkErrorCode(started.error) !== "form_identifier_not_found") {
        setError(clerkErrorMessage(started.error));
        return;
      }
      // No account with this email yet: the same code creates one.
      const created = await signUp.create({ emailAddress: address });
      if (created.error) { setError(clerkErrorMessage(created.error)); return; }
      const sent = await signUp.verifications.sendEmailCode();
      if (sent.error) { setError(clerkErrorMessage(sent.error)); return; }
      setStep({ kind: "code", mode: "signUp", email: address });
    } finally {
      setBusy(false);
    }
  }

  async function verify() {
    if (step.kind !== "code" || !code.trim() || busy) return;
    setBusy(true); setError("");
    try {
      const navigate = () => { router.replace("/"); };
      if (step.mode === "signIn") {
        const checked = await signIn.emailCode.verifyCode({ code: code.trim() });
        if (checked.error) { setError(clerkErrorMessage(checked.error)); return; }
        if (signIn.status !== "complete") {
          setError("This account needs another sign-in step that the app doesn't support yet. Sign in on the web instead.");
          return;
        }
        await signIn.finalize({ navigate });
      } else {
        const checked = await signUp.verifications.verifyEmailCode({ code: code.trim() });
        if (checked.error) { setError(clerkErrorMessage(checked.error)); return; }
        if (signUp.status !== "complete") {
          setError("Your account needs details the app can't ask for yet. Finish signing up on the web.");
          return;
        }
        await signUp.finalize({ navigate });
      }
    } finally {
      setBusy(false);
    }
  }

  function startOver() {
    setStep({ kind: "email" }); setCode(""); setError("");
  }

  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: c.bg }}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <ScrollView contentContainerStyle={{ flexGrow: 1, justifyContent: "center", padding: space[6], gap: space[5] }}
          keyboardShouldPersistTaps="handled">
          <View style={{ gap: space[2] }}>
            <Heading>{step.kind === "email" ? "Sign In to Recourse" : "Check Your Email"}</Heading>
            <Txt tone="muted">
              {step.kind === "email"
                ? "Enter your email and we'll send you a code. New here? The same code creates your account."
                : `We sent a code to ${step.email}. Enter it to continue.`}
            </Txt>
          </View>
          {step.kind === "email" ? (
            <Field label="Email" value={email} onChangeText={setEmail} autoCapitalize="none" autoCorrect={false}
              keyboardType="email-address" autoComplete="email" textContentType="emailAddress"
              returnKeyType="send" onSubmitEditing={() => void sendCode()} editable={!busy} />
          ) : (
            <Field label="Code" value={code} onChangeText={setCode} keyboardType="number-pad"
              autoComplete="one-time-code" textContentType="oneTimeCode" maxLength={8}
              returnKeyType="done" onSubmitEditing={() => void verify()} editable={!busy} />
          )}
          {error ? <ErrorText>{error}</ErrorText> : null}
          {step.kind === "email" ? (
            <Button label="Send Code" onPress={() => void sendCode()} busy={busy} disabled={!email.trim()} />
          ) : (
            <View style={{ gap: space[3] }}>
              <Button label="Continue" onPress={() => void verify()} busy={busy} disabled={!code.trim()} />
              <Button label="Use a different email" variant="link" onPress={startOver} disabled={busy} />
            </View>
          )}
          <Txt tone="subtle" size="sm">
            Recourse helps you understand and prepare your matter. It isn't a lawyer and doesn't give legal advice.
          </Txt>
          <View style={{ flexDirection: "row", gap: space[4] }}>
            {/* Served by the same host as the API in production (Firebase Hosting). */}
            <Button variant="link" label="Privacy policy"
              onPress={() => void Linking.openURL(`${API_BASE_URL}/privacy-policy/`)} />
            <Button variant="link" label="Terms of service"
              onPress={() => void Linking.openURL(`${API_BASE_URL}/terms-of-service/`)} />
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}
