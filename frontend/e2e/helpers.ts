import { expect, type Page } from "@playwright/test";

export type Theme = "light" | "dark";
// Fixture times are relative to now; a fixed clock keeps screenshots stable.
export const NOW = new Date("2026-11-11T10:00:00Z");

export type Screen = "client" | "console" | "new" | "personal";
export async function open(page: Page, screen: Screen, theme: Theme) {
  await page.clock.setFixedTime(NOW);
  await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
  await page.goto(`/preview.html#${screen}`);
  await page.evaluate(() => document.fonts.ready);
}

// On phones the navigation is behind the menu button.
export async function openNav(page: Page) {
  const menu = page.getByRole("button", { name: "Open menu" });
  if (await menu.isVisible()) await menu.click();
}

export async function openMatter(page: Page) {
  await openNav(page);
  // From the sidebar; home also lists recent chats with the same names.
  await page.getByRole("navigation", { name: "Your chats" }).getByRole("button", { name: /Tenancy deposit not returned/ }).click();
  await expect(page.getByText("Hale & Okafor Housing Desk").first()).toBeVisible();
}

// The contact stepper at its second step, choosing what to share.
export async function openDisclosure(page: Page) {
  await page.getByRole("button", { name: "Contact a lawyer" }).click();
  await page.getByRole("checkbox").first().check();
  await page.getByRole("button", { name: "Next: What to Share" }).click();
  await expect(page.getByRole("heading", { name: "Choose What to Share" })).toBeVisible();
}

export async function openTab(page: Page, name: string) {
  await page.getByRole("tab", { name: new RegExp(`^${name}`) }).click();
}

export async function openDirectory(page: Page) {
  await openNav(page);
  await page.getByRole("button", { name: "Find a lawyer" }).click();
  await expect(page.getByRole("heading", { name: "Find a lawyer" })).toBeVisible();
  await expect(page.getByText(/who may help/)).toBeVisible();
}
