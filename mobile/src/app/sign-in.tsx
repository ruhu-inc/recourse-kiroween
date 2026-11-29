// Sign in or create an account with a one-time code sent by email, through
// the same Clerk instance as the web app. Sign in with Apple joins this screen
// when social sign-in is offered (App Store guideline 4.8), which needs the
// Apple developer account.
import { useState } from "react";
import { Image, KeyboardAvoidingView, Linking, Platform, ScrollView, Switch, View } from "react-native";
import { ChevronLeft } from "lucide-react-native";
import { Redirect, router } from "expo-router";
import { SafeAreaView } from "react-native-safe-area-context";
import { useAuth, useClerk, useSession, useSignIn, useSignUp } from "@clerk/expo";
import { IconButton } from "@/components/IconButton";
import { PendingAccountTask } from "@/components/PendingAccountTask";
import { SignInUnavailable } from "@/components/SignInUnavailable";
import { API_BASE_URL } from "@/config";
import { clerkErrorCode, clerkErrorMessage } from "@/lib/clerkErrors";
import { Button, ErrorText, Heading, InlineField, Txt } from "@/components/ui";
import { radius, space, text, TOUCH, usePalette } from "@/theme";

type Step =
  | { kind: "email" }
  | { kind: "code"; mode: "signIn" | "signUp"; email: string }
  // A new account the Clerk instance won't create without these details.
  | { kind: "details"; fields: DetailField[] };

// The sign-up details this screen can ask for. Anything else Clerk requires
// sends the person to finish on the web.
const DETAIL_FIELDS = ["first_name", "last_name", "password", "legal_accepted"] as const;
type DetailField = (typeof DETAIL_FIELDS)[number];
const isDetailField = (f: string): f is DetailField => (DETAIL_FIELDS as readonly string[]).includes(f);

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
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [password, setPassword] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [notice, setNotice] = useState("");

  const { status } = useClerk();
  const { session } = useSession();
  if (isSignedIn) return <Redirect href="/" />;
  if (status === "error") return <SignInUnavailable />;
  if (session?.currentTask) return <PendingAccountTask taskKey={session.currentTask.key} />;

  async function sendCode() {
    const address = email.trim();
    if (!address || busy) return;
    setBusy(true); setError(""); setNotice("");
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
    setBusy(true); setError(""); setNotice("");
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
        if (signUp.status === "complete") { await signUp.finalize({ navigate }); return; }
        const missing = signUp.missingFields.map(String);
        if (signUp.status === "missing_requirements" && missing.length && missing.every(isDetailField)) {
          setStep({ kind: "details", fields: missing });
          return;
        }
        setError("Your account needs details the app can't ask for yet. Finish signing up on the web.");
      }
    } finally {
      setBusy(false);
    }
  }

  const needs = (f: DetailField) => step.kind === "details" && step.fields.includes(f);
  const detailsReady = step.kind === "details"
    && (!needs("first_name") || !!firstName.trim())
    && (!needs("last_name") || !!lastName.trim())
    && (!needs("password") || password.length > 0)
    && (!needs("legal_accepted") || accepted);

  async function finishSignUp() {
    if (step.kind !== "details" || !detailsReady || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const updated = await signUp.update({
        ...(needs("first_name") ? { firstName: firstName.trim() } : {}),
        ...(needs("last_name") ? { lastName: lastName.trim() } : {}),
        ...(needs("password") ? { password } : {}),
        ...(needs("legal_accepted") ? { legalAccepted: accepted } : {}),
      });
      if (updated.error) { setError(clerkErrorMessage(updated.error)); return; }
      if (signUp.status !== "complete") {
        setError("Your account needs details the app can't ask for yet. Finish signing up on the web.");
        return;
      }
      await signUp.finalize({ navigate: () => { router.replace("/"); } });
    } finally {
      setBusy(false);
    }
  }

  function startOver() {
    setStep({ kind: "email" }); setCode(""); setError(""); setNotice("");
  }

  async function resend() {
    if (step.kind !== "code" || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const sent = step.mode === "signIn"
        ? await signIn.emailCode.sendCode()
        : await signUp.verifications.sendEmailCode();
      if (sent.error) { setError(clerkErrorMessage(sent.error)); return; }
      setNotice(`A new code is on its way to ${step.email}.`);
    } finally {
      setBusy(false);
    }
  }

  const title = step.kind === "email" ? "Sign In or Sign Up" : step.kind === "code" ? "Check Your Inbox" : "Finish Your Account";
  const intro = step.kind === "email"
    ? "Enter your email and we'll send you a code. New here? The same code creates your account."
    : step.kind === "code"
      ? `Enter the code we just sent to ${step.email}.`
      : "Your email is confirmed. A few details finish your new account.";
  const openTerms = () => void Linking.openURL(`${API_BASE_URL}/terms-of-service/`);
  // Served by the same host as the API in production (Firebase Hosting).
  const openPrivacy = () => void Linking.openURL(`${API_BASE_URL}/privacy-policy/`);

  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: c.bg }}>
      {/* Back to the email step, where the platform puts back. */}
      <View style={{ height: TOUCH + space[2], paddingHorizontal: space[2], justifyContent: "center" }}>
        {step.kind !== "email" ? (
          <IconButton label="Use a different email" onPress={startOver}>
            <ChevronLeft size={24} color={c.text} />
          </IconButton>
        ) : null}
      </View>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <ScrollView contentContainerStyle={{ flexGrow: 1, paddingHorizontal: space[6], paddingTop: space[4], gap: space[5] }}
          keyboardShouldPersistTaps="handled">
          <View style={{ alignItems: "center", gap: space[3] }}>
            <Image source={MARK} accessibilityIgnoresInvertColors
              style={{ width: space[8], height: space[8], tintColor: c.text }} />
            <Heading level={2} style={{ textAlign: "center", fontSize: text.xl, lineHeight: text.xl * 1.25 }}>{title}</Heading>
            <Txt tone="muted" style={{ textAlign: "center" }}>{intro}</Txt>
          </View>

          <View style={{ gap: space[3] }}>
            {step.kind === "email" ? (
              <InlineField label="Email" value={email} onChangeText={setEmail} autoCapitalize="none" autoCorrect={false}
                keyboardType="email-address" autoComplete="email" textContentType="emailAddress"
                returnKeyType="go" onSubmitEditing={() => void sendCode()} editable={!busy} />
            ) : step.kind === "code" ? (
              <InlineField label="Code" value={code} onChangeText={setCode} keyboardType="number-pad"
                autoComplete="one-time-code" textContentType="oneTimeCode" maxLength={8}
                returnKeyType="done" onSubmitEditing={() => void verify()} editable={!busy} />
            ) : (
              <>
                {needs("first_name") ? (
                  <InlineField label="First Name" value={firstName} onChangeText={setFirstName} autoComplete="given-name"
                    textContentType="givenName" editable={!busy} />
                ) : null}
                {needs("last_name") ? (
                  <InlineField label="Last Name" value={lastName} onChangeText={setLastName} autoComplete="family-name"
                    textContentType="familyName" editable={!busy} />
                ) : null}
                {needs("password") ? (
                  <InlineField label="Password" value={password} onChangeText={setPassword}
                    secureTextEntry autoComplete="new-password" textContentType="newPassword" editable={!busy} />
                ) : null}
                {needs("legal_accepted") ? (
                  <View style={{ flexDirection: "row", alignItems: "center", gap: space[3], paddingTop: space[1] }}>
                    <Switch value={accepted} onValueChange={setAccepted} disabled={busy}
                      accessibilityLabel="I agree to the Terms of Service and Privacy Policy"
                      trackColor={{ true: c.primary, false: c.borderStrong }} />
                    <Txt tone="muted" size="sm" style={{ flex: 1 }}>
                      {"I agree to the "}
                      <Txt size="sm" style={{ textDecorationLine: "underline" }} onPress={openTerms}
                        accessibilityRole="link">Terms of Service</Txt>
                      {" and "}
                      <Txt size="sm" style={{ textDecorationLine: "underline" }} onPress={openPrivacy}
                        accessibilityRole="link">Privacy Policy</Txt>
                    </Txt>
                  </View>
                ) : null}
              </>
            )}
            {error ? <ErrorText>{error}</ErrorText> : null}
            {notice ? <Txt tone="muted" size="sm" accessibilityLiveRegion="polite">{notice}</Txt> : null}
          </View>

          <View style={{ gap: space[2] }}>
            {step.kind === "email" ? (
              <Button label="Continue" onPress={() => void sendCode()} busy={busy} disabled={!email.trim()} style={PILL} />
            ) : step.kind === "details" ? (
              <Button label="Continue" onPress={() => void finishSignUp()} busy={busy} disabled={!detailsReady} style={PILL} />
            ) : (
              <>
                <Button label="Continue" onPress={() => void verify()} busy={busy} disabled={!code.trim()} style={PILL} />
                <Button label="Resend Email" variant="link" onPress={() => void resend()} disabled={busy}
                  style={{ alignSelf: "center", minHeight: TOUCH }} textStyle={{ textDecorationLine: "none" }} />
              </>
            )}
          </View>

          {/* The small print sits at the foot of the screen. */}
          <View style={{ flex: 1, justifyContent: "flex-end", alignItems: "center", gap: space[2], paddingBottom: space[4] }}>
            <Txt tone="subtle" size="sm" style={{ textAlign: "center" }}>
              Recourse helps you understand and prepare your matter. It isn't a lawyer and doesn't give legal advice.
            </Txt>
            <View style={{ flexDirection: "row", alignItems: "center", gap: space[3] }}>
              <Button variant="link" label="Terms of Service" onPress={openTerms} textStyle={FOOT_LINK(c.textMuted)} />
              <Txt tone="subtle" size="sm">·</Txt>
              <Button variant="link" label="Privacy Policy" onPress={openPrivacy} textStyle={FOOT_LINK(c.textMuted)} />
            </View>
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const MARK = require("../../assets/images/mark.png");
// The sign-in actions are full-width pills, a step taller than the in-app buttons.
const PILL = { minHeight: 52, borderRadius: radius.full };
const FOOT_LINK = (color: string) => ({ color, fontSize: text.sm });
