// Keyboard and focus behaviour that an automated scan cannot see.
import { expect, test } from "@playwright/test";
import { open, openMatter } from "./helpers";

test("console tabs move with arrow keys, Home and End", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Same behaviour on every size");
  await open(page, "console", "light");
  const inbox = page.getByRole("tab", { name: /^Inbox/ });
  await inbox.focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: /^Agent/ })).toBeFocused();
  await expect(page.getByRole("tab", { name: /^Agent/ })).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("End");
  await expect(page.getByRole("tab", { name: /^Team/ })).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(inbox).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await expect(page.getByRole("tab", { name: /^Team/ })).toBeFocused();
  await page.keyboard.press("Home");
  await expect(inbox).toHaveAttribute("aria-selected", "true");
  // Only the selected tab is in the Tab order.
  await expect(page.getByRole("tab", { name: /^Agent/ })).toHaveAttribute("tabindex", "-1");
});

test("the phone facts sheet keeps focus inside and returns it on close", async ({ page }, info) => {
  test.skip(info.project.name !== "phone", "The sheet exists only on narrow screens");
  await open(page, "client", "light");
  await openMatter(page);
  const toggle = page.getByRole("button", { name: /Matter facts/ });
  await toggle.click();
  const sheet = page.getByRole("dialog", { name: "Matter facts" });
  await expect(sheet).toBeVisible();
  await expect(page.getByRole("button", { name: "Back to conversation" })).toBeFocused();
  for (let i = 0; i < 25; i += 1) {
    await page.keyboard.press(i % 7 === 6 ? "Shift+Tab" : "Tab");
    expect(await sheet.evaluate((el) => el.contains(document.activeElement))).toBe(true);
  }
  await page.keyboard.press("Escape");
  await expect(sheet).toBeHidden();
  await expect(toggle).toBeFocused();
});

test("the composer takes several lines and sends with Enter", async ({ page }) => {
  await open(page, "client", "light");
  await openMatter(page);
  const composer = page.getByRole("textbox", { name: "Message your agent" });
  await composer.click();
  await composer.pressSequentially("The agency kept my deposit.");
  await page.keyboard.press("Shift+Enter");
  await composer.pressSequentially("They have not replied since September.");
  await expect(composer).toHaveValue("The agency kept my deposit.\nThey have not replied since September.");
  await page.keyboard.press("Enter");
  await expect(composer).toHaveValue("");
  await expect(page.getByText("They have not replied since September.")).toBeVisible();
  // The working indicator in the conversation, announced to screen readers.
  await expect(page.locator(".msg-working [role=status]")).toHaveText(/is preparing a response/);
  await expect(page.getByText("I've added that to your matter")).toBeVisible({ timeout: 10_000 });
});

test("every interactive element shows a focus ring", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Same styles on every size");
  await open(page, "client", "light");
  await openMatter(page);
  const missing: string[] = [];
  for (let i = 0; i < 30; i += 1) {
    await page.keyboard.press("Tab");
    const ring = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      if (!el || el === document.body) return "body";
      const style = getComputedStyle(el);
      const parent = el.closest(".composer-field");
      const parentStyle = parent ? getComputedStyle(parent) : null;
      const visible = style.boxShadow !== "none" || style.outlineStyle !== "none"
        || (parentStyle && parentStyle.boxShadow !== "none");
      return visible ? "ok" : `${el.tagName.toLowerCase()} "${(el.textContent ?? "").trim().slice(0, 30)}"`;
    });
    if (ring !== "ok" && ring !== "body") missing.push(ring);
  }
  expect(missing).toEqual([]);
});

test("the phone menu keeps focus inside, closes with Escape and returns focus", async ({ page }, info) => {
  test.skip(info.project.name !== "phone", "The menu is a drawer only on narrow screens");
  await open(page, "personal", "light");
  const menu = page.getByRole("button", { name: "Open menu" });
  await menu.click();
  const drawer = page.getByRole("dialog", { name: "Navigation" });
  await expect(drawer).toBeVisible();
  await expect(page.getByRole("button", { name: "Close menu" })).toBeFocused();
  for (let i = 0; i < 20; i += 1) {
    await page.keyboard.press(i % 6 === 5 ? "Shift+Tab" : "Tab");
    expect(await drawer.evaluate((el) => el.contains(document.activeElement))).toBe(true);
  }
  await page.keyboard.press("Escape");
  await expect(drawer).toBeHidden();
  await expect(menu).toBeFocused();
});

test("a lawyer chosen in Find a lawyer is selected when contacting them", async ({ page }) => {
  await open(page, "personal", "light");
  const menu = page.getByRole("button", { name: "Open menu" });
  if (await menu.isVisible()) await menu.click();
  await page.getByRole("button", { name: "Find a lawyer" }).click();
  await page.getByRole("button", { name: "Ask about this matter" }).first().click();
  await expect(page.getByRole("heading", { name: "Choose who to contact" })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: /Hale & Okafor Housing Desk/ })).toBeChecked();
});

test("the choice after sign-up is saved to the account and opens practice setup", async ({ page }) => {
  await open(page, "new", "light");
  await page.getByRole("radio", { name: /As a lawyer or law firm/ }).click();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { name: "Create your agent" })).toBeVisible();
  expect(await page.evaluate(() => (globalThis as { __savedAccountRole?: string }).__savedAccountRole)).toBe("professional");
});

test("choosing a handle explains look-alikes and offers alternatives", async ({ page }) => {
  await open(page, "client", "light");
  const menu = page.getByRole("button", { name: "Open menu" });
  if (await menu.isVisible()) await menu.click();
  await page.getByRole("button", { name: "Agents", exact: true }).click();
  await page.getByRole("button", { name: "Change" }).click();
  const field = page.getByRole("textbox", { name: "New handle" });
  await field.fill("ha1e-okafor");
  await expect(page.getByRole("status").filter({ hasText: "Too similar to @hale-okafor." })).toBeVisible();
  await page.getByRole("button", { name: "@hale-okafor-lagos" }).click();
  await expect(field).toHaveValue("hale-okafor-lagos");
  await expect(page.getByText("@hale-okafor-lagos is available.")).toBeVisible();
  await field.fill("Hale--Okafor");
  await expect(page.getByText(/single hyphens/)).toBeVisible();
});
