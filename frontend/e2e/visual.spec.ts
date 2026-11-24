// Visual regression: key screens must match their approved screenshots.
// After an intended design change, review the new images and run
// `npm run test:visual:update` to approve them.
import { expect, test } from "@playwright/test";
import { open, openDirectory, openDisclosure, openMatter, openTab, type Theme } from "./helpers";

for (const theme of ["light", "dark"] as Theme[]) {
  test.describe(theme, () => {
    test("client home", async ({ page }) => {
      await open(page, "personal", theme);
      await expect(page.getByRole("heading", { name: "What can I help you with?" })).toBeVisible();
      await expect(page).toHaveScreenshot(`client-home-${theme}.png`);
    });

    test("new account", async ({ page }) => {
      await open(page, "new", theme);
      await expect(page.getByRole("heading", { name: "How will you use Recourse?" })).toBeVisible();
      await expect(page).toHaveScreenshot(`onboarding-${theme}.png`);
    });

    test("find a lawyer", async ({ page }) => {
      await open(page, "personal", theme);
      await openDirectory(page);
      await expect(page).toHaveScreenshot(`find-a-lawyer-${theme}.png`);
    });

    test("agent builder", async ({ page }) => {
      await open(page, "client", theme);
      const menu = page.getByRole("button", { name: "Open menu" });
      if (await menu.isVisible()) await menu.click();
      await page.getByRole("button", { name: "Agents", exact: true }).click();
      await expect(page.getByRole("log", { name: "Builder conversation" })).toBeVisible();
      await page.waitForTimeout(300);
      await expect(page).toHaveScreenshot(`agent-builder-${theme}.png`);
    });

    test("client conversation", async ({ page }) => {
      await open(page, "client", theme);
      await openMatter(page);
      await page.waitForTimeout(400); // let the timeline settle at the newest message
      await expect(page).toHaveScreenshot(`client-conversation-${theme}.png`);
    });

    test("client sharing preview", async ({ page }) => {
      await open(page, "client", theme);
      await openMatter(page);
      await openDisclosure(page);
      await expect(page).toHaveScreenshot(`client-sharing-${theme}.png`);
    });

    test("console inbox", async ({ page }, info) => {
      await open(page, "console", theme);
      // Desktop shows the list beside the open draft; phones show the list first.
      if (info.project.name === "phone") await expect(page.getByRole("button", { name: /Hale & Okafor Housing Desk/ }).first()).toBeVisible();
      else await expect(page.getByRole("button", { name: "Open conversation" }).first()).toBeVisible();
      await expect(page).toHaveScreenshot(`console-inbox-${theme}.png`);
    });

    test("console conversations", async ({ page }) => {
      await open(page, "console", theme);
      await openTab(page, "Conversations");
      await page.getByRole("button", { name: /Hale & Okafor Housing Desk/ }).first().click();
      await expect(page.getByRole("button", { name: "Take over conversation" })).toBeVisible();
      await expect(page).toHaveScreenshot(`console-conversations-${theme}.png`);
    });

    test("facts sheet", async ({ page }, info) => {
      test.skip(info.project.name !== "phone", "A sheet only on narrow screens");
      await open(page, "client", theme);
      await openMatter(page);
      // Facts are the inspector's first tab; on phones the inspector is a sheet.
      await page.getByRole("button", { name: /^Inspector/ }).click();
      await expect(page.getByRole("dialog", { name: "Matter inspector" })).toBeVisible();
      await expect(page.getByRole("tab", { name: /^Facts/ })).toHaveAttribute("aria-selected", "true");
      await expect(page).toHaveScreenshot(`facts-sheet-${theme}.png`);
    });
  });
}
