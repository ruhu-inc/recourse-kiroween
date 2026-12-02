import { authErrorCode, authErrorMessage } from "@/lib/authErrors";

test("reads the code from a Firebase Auth error object", () => {
  expect(authErrorCode({ code: "auth/invalid-credential" })).toBe("auth/invalid-credential");
  expect(authErrorCode(null)).toBeNull();
});

test("maps common Firebase Auth sign-in failures to plain words", () => {
  expect(authErrorMessage({ code: "auth/invalid-credential" })).toBe(
    "Email or password didn't match. Check them and try again.",
  );
  expect(authErrorMessage({ code: "auth/weak-password" })).toBe(
    "Choose a password with at least 6 characters.",
  );
  expect(authErrorMessage({ code: "auth/too-many-requests" })).toBe(
    "Too many tries. Wait a moment and try again.",
  );
});

test("falls back to the error message, then a generic one", () => {
  expect(authErrorMessage({ code: "auth/unknown", message: "Custom message." })).toBe("Custom message.");
  expect(authErrorMessage(null)).toBe("That didn't work. Try again.");
});
