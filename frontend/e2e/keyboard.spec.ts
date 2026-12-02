// Keyboard and focus behaviour that an automated scan cannot see.
import { expect, test } from "@playwright/test";
import { open, openMatter, openNav } from "./helpers";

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

test("the phone inspector sheet keeps focus inside and returns it on close", async ({ page }, info) => {
  test.skip(info.project.name !== "phone", "The sheet exists only on narrow screens");
  await open(page, "client", "light");
  await openMatter(page);
  const toggle = page.getByRole("button", { name: /^Inspector/ });
  await toggle.click();
  const sheet = page.getByRole("dialog", { name: "Matter inspector" });
  await expect(sheet).toBeVisible();
  await expect(page.getByRole("button", { name: "Close matter inspector" })).toBeFocused();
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
  await page.getByRole("button", { name: "Change", exact: true }).click();
  const field = page.getByRole("textbox", { name: "New handle" });
  await field.fill("ha1e-okafor");
  await expect(page.getByRole("status").filter({ hasText: "Too similar to @hale-okafor." })).toBeVisible();
  await page.getByRole("button", { name: "@hale-okafor-lagos" }).click();
  await expect(field).toHaveValue("hale-okafor-lagos");
  await expect(page.getByText("@hale-okafor-lagos is available.")).toBeVisible();
  await field.fill("Hale--Okafor");
  await expect(page.getByText(/single hyphens/)).toBeVisible();
});

test("a firm manages its handle and proves its website domain", async ({ page }) => {
  await open(page, "client", "light");
  await openNav(page);
  await page.getByRole("button", { name: "Team", exact: true }).click();
  // Another firm's prefix is refused with the reason, and an alternative.
  await page.getByRole("button", { name: "Change", exact: true }).click();
  const field = page.getByRole("textbox", { name: "New firm handle" });
  await field.fill("northgate-legal");
  await expect(page.getByRole("status").filter({ hasText: "belong to Northgate Tenant Law" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Save firm handle" })).toBeDisabled();
  await page.getByRole("button", { name: "@hale-okafor-tenancy" }).click();
  await expect(field).toHaveValue("hale-okafor-tenancy");
  await page.getByRole("button", { name: "Cancel" }).click();
  // A new domain shows the exact DNS record to publish; checking says what was found.
  await page.getByRole("textbox", { name: "Domain" }).fill("okafor.law");
  await page.getByRole("button", { name: "Add domain" }).click();
  const added = page.getByRole("listitem").filter({ hasText: "_recourse.okafor.law" });
  await expect(added).toBeVisible();
  await added.getByRole("button", { name: "Check now" }).click();
  await expect(added.getByText("No TXT record found yet.")).toBeVisible();
  // Three domains is the limit, so the form gives way to the reason.
  await expect(page.getByText("A firm can add up to three domains.")).toBeVisible();
  await added.getByRole("button", { name: "Remove" }).click();
  await expect(page.getByText("_recourse.okafor.law")).toBeHidden();
  await expect(page.getByRole("button", { name: "Add domain" })).toBeVisible();
});

test("a public page's link opens Find a lawyer on that agent", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-11-11T10:00:00Z"));
  await page.goto("/preview.html?agent=%40hale-okafor-housing#client");
  await expect(page.getByRole("heading", { name: "Find a lawyer" })).toBeVisible();
  await expect(page.getByRole("searchbox", { name: "Describe what you need" }))
    .toHaveValue("@hale-okafor-housing");
  await expect(page.getByText("part of @hale-okafor").first()).toBeVisible();
  expect(new URL(page.url()).searchParams.get("agent")).toBeNull();
});

test("the sidebar collapses to icons, keeps their names and is remembered", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "Phones use the drawer instead");
  await open(page, "client", "light");
  const sidebar = page.locator("#app-sidebar");
  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  await expect(page.getByRole("button", { name: "Expand sidebar" })).toHaveAttribute("aria-expanded", "false");
  await expect.poll(async () => (await sidebar.boundingBox())?.width ?? 999).toBeLessThan(80);
  // Icons keep their names for screen readers and show them as tooltips.
  const inbox = sidebar.getByRole("button", { name: "Inbox", exact: true });
  await expect(inbox).toHaveAttribute("title", "Inbox");
  await page.reload();
  await expect(page.getByRole("button", { name: "Expand sidebar" })).toBeVisible();
  // The practice's sections are in the sidebar, so its own row of tabs is hidden.
  await inbox.click();
  await expect(page.getByRole("tablist", { name: "Your practice" })).toBeHidden();
  await expect(inbox).toHaveAttribute("aria-current", "page");
  await page.getByRole("button", { name: "Expand sidebar" }).click();
  await expect(page.getByRole("button", { name: "Collapse sidebar" })).toHaveAttribute("aria-expanded", "true");
  await expect.poll(async () => (await sidebar.boundingBox())?.width ?? 0).toBeGreaterThan(200);
});
