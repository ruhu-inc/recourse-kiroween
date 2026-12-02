// Automated WCAG 2.1 AA scan of every main screen in both themes. axe-core
// catches roughly a third of accessibility problems; keyboard.spec.ts covers
// the interactions it cannot see.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { open, openDirectory, openDisclosure, openMatter, openNav, openTab, type Theme } from "./helpers";

async function scan(page: Page) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  const summary = results.violations.map((v) =>
    `${v.id} (${v.impact}): ${v.help}\n  ${v.nodes.slice(0, 3).map((n) => n.target.join(" ") + " — " + (n.failureSummary ?? "").split("\n").slice(1, 2).join("")).join("\n  ")}`);
  expect(summary, summary.join("\n")).toEqual([]);
}

for (const theme of ["light", "dark"] as Theme[]) {
  test.describe(`${theme} theme`, () => {
    test("new account: how will you use Recourse", async ({ page }) => {
      await open(page, "new", theme);
      await expect(page.getByRole("heading", { name: "How will you use Recourse?" })).toBeVisible();
      await page.getByRole("radio", { name: /As a lawyer or law firm/ }).click();
      await scan(page);
    });

    test("personal: new chat and navigation", async ({ page }) => {
      await open(page, "personal", theme);
      await expect(page.getByRole("heading", { name: "What's going on?" })).toBeVisible();
      await openNav(page);
      // Setting up a practice is in the account menu, which is scanned open.
      await page.getByRole("button", { name: /Personal account/ }).click();
      await expect(page.getByRole("menuitem", { name: "Set Up Your Practice" })).toBeVisible();
      await scan(page);
    });

    test("practice: changing a handle", async ({ page }) => {
      await open(page, "client", theme);
      const menu = page.getByRole("button", { name: "Open menu" });
      if (await menu.isVisible()) await menu.click();
      await page.getByRole("button", { name: "Agents", exact: true }).click();
      await page.getByRole("button", { name: "Change", exact: true }).click();
      await page.getByRole("textbox", { name: "New handle" }).fill("ha1e-okafor");
      await expect(page.getByText("Too similar to @hale-okafor.")).toBeVisible();
      await scan(page);
    });

    test("practice: firm handle and website domains", async ({ page }) => {
      await open(page, "client", theme);
      await openNav(page);
      await page.getByRole("button", { name: "Team", exact: true }).click();
      await expect(page.getByRole("heading", { name: "Website domains" })).toBeVisible();
      await expect(page.getByText("_recourse.hale-okafor.co.uk")).toBeVisible();
      await page.getByRole("button", { name: "Change", exact: true }).click();
      await page.getByRole("textbox", { name: "New firm handle" }).fill("northgate-legal");
      await expect(page.getByText(/belong to Northgate Tenant Law/)).toBeVisible();
      await scan(page);
    });

    test("personal: find a lawyer", async ({ page }) => {
      await open(page, "personal", theme);
      await openDirectory(page);
      await scan(page);
    });

    test("client: conversation and facts", async ({ page }) => {
      await open(page, "client", theme);
      await openMatter(page);
      await scan(page);
    });

    test("client: sharing preview", async ({ page }) => {
      await open(page, "client", theme);
      await openMatter(page);
      await openDisclosure(page);
      await scan(page);
    });

    for (const tab of ["Inbox", "Agent", "Conversations", "Connections", "Team"]) {
      test(`console: ${tab}`, async ({ page }) => {
        await open(page, "console", theme);
        await openTab(page, tab);
        if (tab === "Conversations") {
          await page.getByRole("button", { name: /Hale & Okafor Housing Desk/ }).first().click();
          await expect(page.getByRole("button", { name: "Take over conversation" })).toBeVisible();
        }
        await page.waitForLoadState("networkidle");
        await scan(page);
      });
    }
  });
}
