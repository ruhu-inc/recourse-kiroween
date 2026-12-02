// Sign in or create an account with email and password through Firebase Auth,
// sharing the same Firebase project as the web app and API.
import { useState } from "react";
import { Image, KeyboardAvoidingView, Platform, ScrollView, View } from "react-native";
import { Redirect, router } from "expo-router";
import { SafeAreaView } from "react-native-safe-area-context";
import { SignInUnavailable } from "@/components/SignInUnavailable";
import { openLegalPage } from "@/lib/legal";
import { authErrorMessage } from "@/lib/authErrors";
import { useFirebaseAuth } from "@/lib/firebaseAuth";
import { Button, ErrorText, Heading, InlineField, Txt } from "@/components/ui";
import { radius, space, text, TOUCH, usePalette } from "@/theme";

type Mode = "signIn" | "signUp" | "reset";

export default function SignIn() {
  const c = usePalette();
  const { isSignedIn, status, signInWithEmail, signUpWithEmail, sendPasswordReset } = useFirebaseAuth();
  const [mode, setMode] = useState<Mode>("signIn");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  if (isSignedIn) return <Redirect href="/" />;
  if (status === "error") return <SignInUnavailable />;

  async function submit() {
    const address = email.trim();
    if (!address || busy) return;
    if (mode !== "reset" && !password) return;
    setBusy(true); setError(""); setNotice("");
    try {
      if (mode === "signIn") {
        await signInWithEmail(address, password);
        router.replace("/");
      } else if (mode === "signUp") {
        await signUpWithEmail(address, password);
        router.replace("/");
      } else {
        await sendPasswordReset(address);
        setNotice(`If an account exists for ${address}, a password reset link is on its way.`);
      }
    } catch (e) {
      setError(authErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  function switchMode(next: Mode) {
    setMode(next);
    setError("");
    setNotice("");
  }

  const title = mode === "signIn" ? "Sign In" : mode === "signUp" ? "Create Account" : "Reset Password";
  const intro = mode === "signIn"
    ? "Sign in with your email and password to access your matters."
    : mode === "signUp"
      ? "Create a Recourse account with your email and a password."
      : "Enter your email and we'll send you a password reset link.";
  const submitLabel = mode === "signIn" ? "Sign In" : mode === "signUp" ? "Create Account" : "Send Reset Link";
  const openTerms = () => openLegalPage("terms-of-service");
  const openPrivacy = () => openLegalPage("privacy-policy");

  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: c.bg }}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <ScrollView contentContainerStyle={{ flexGrow: 1, paddingHorizontal: space[6], paddingTop: space[8], gap: space[5] }}
          keyboardShouldPersistTaps="handled">
          <View style={{ alignItems: "center", gap: space[3] }}>
            <Image source={MARK} accessibilityIgnoresInvertColors
              style={{ width: space[8], height: space[8], tintColor: c.text }} />
            <Heading level={2} style={{ textAlign: "center", fontSize: text.xl, lineHeight: text.xl * 1.25 }}>{title}</Heading>
            <Txt tone="muted" style={{ textAlign: "center" }}>{intro}</Txt>
          </View>

          <View style={{ gap: space[3] }}>
            <InlineField label="Email" value={email} onChangeText={setEmail} autoCapitalize="none" autoCorrect={false}
              keyboardType="email-address" autoComplete="email" textContentType="emailAddress"
              returnKeyType={mode === "reset" ? "go" : "next"}
              onSubmitEditing={mode === "reset" ? () => void submit() : undefined}
              editable={!busy} />
            {mode !== "reset" ? (
              <InlineField label="Password" value={password} onChangeText={setPassword}
                secureTextEntry autoComplete={mode === "signUp" ? "new-password" : "current-password"}
                textContentType={mode === "signUp" ? "newPassword" : "password"}
                returnKeyType="go" onSubmitEditing={() => void submit()} editable={!busy} />
            ) : null}
            {error ? <ErrorText>{error}</ErrorText> : null}
            {notice ? <Txt tone="muted" size="sm" accessibilityLiveRegion="polite">{notice}</Txt> : null}
          </View>

          <View style={{ gap: space[2] }}>
            <Button
              label={submitLabel}
              onPress={() => void submit()}
              busy={busy}
              disabled={!email.trim() || (mode !== "reset" && !password)}
              style={PILL}
            />
            {mode === "signIn" ? (
              <>
                <Button label="Create an Account" variant="link" onPress={() => switchMode("signUp")} disabled={busy}
                  style={{ alignSelf: "center", minHeight: TOUCH }} textStyle={{ textDecorationLine: "none" }} />
                <Button label="Forgot Password?" variant="link" onPress={() => switchMode("reset")} disabled={busy}
                  style={{ alignSelf: "center", minHeight: TOUCH }} textStyle={{ textDecorationLine: "none" }} />
              </>
            ) : (
              <Button label="Back to Sign In" variant="link" onPress={() => switchMode("signIn")} disabled={busy}
                style={{ alignSelf: "center", minHeight: TOUCH }} textStyle={{ textDecorationLine: "none" }} />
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
