import { clerkErrorCode, clerkErrorMessage } from "@/lib/clerkErrors";

test("reads the first API error's code", () => {
  const error = { errors: [{ code: "form_identifier_not_found", message: "Couldn't find your account." }] };
  expect(clerkErrorCode(error)).toBe("form_identifier_not_found");
});

test("says a wrong code in plain words", () => {
  expect(clerkErrorMessage({ code: "form_code_incorrect" })).toBe("That code isn't right. Check the email and try again.");
});

test("falls back to Clerk's long message, then a generic one", () => {
  expect(clerkErrorMessage({ errors: [{ code: "x", longMessage: "Long words." }] })).toBe("Long words.");
  expect(clerkErrorMessage(null)).toBe("That didn't work. Try again.");
});
