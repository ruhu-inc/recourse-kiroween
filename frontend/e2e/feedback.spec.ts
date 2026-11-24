// Notifications and loading placeholders.
import { expect, test } from "@playwright/test";
import { open, openMatter } from "./helpers";

test("confirming a fact shows a notification that can be dismissed", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Facts are a column on desktop");
  await open(page, "client", "light");
  await openMatter(page);
  await page.getByRole("button", { name: "Confirm", exact: true }).first().click();
  const toast = page.locator(".toast-success");
  await expect(toast).toContainText("Landlord type confirmed.");
  await toast.getByRole("button", { name: "Dismiss notification" }).click();
  await expect(toast).toBeHidden();
});

test("loading shows placeholder outlines, announced once", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "On phones the chats list is inside the closed menu");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/preview.html#client");
  const placeholder = page.getByRole("status").filter({ hasText: "Loading your chats" });
  await expect(placeholder).toBeAttached();
  await expect(page.getByRole("navigation", { name: "Your chats" }).getByRole("button", { name: /Faulty laptop refund/ })).toBeAttached();
  await expect(placeholder).toHaveCount(0);
});
