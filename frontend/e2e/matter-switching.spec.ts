import { expect, test } from "@playwright/test";
import { open, openNav } from "./helpers";

test("a delayed matter cannot replace the last selection or its draft", async ({ page }) => {
  await open(page, "client", "light");
  // From the sidebar; home also lists recent chats with the same names.
  const chats = page.getByRole("navigation", { name: "Your chats" });
  const tenancy = chats.getByRole("button", { name: /Tenancy deposit not returned/ });
  const laptop = chats.getByRole("button", { name: /Faulty laptop refund/ });
  const composer = page.getByRole("textbox", { name: "Message your agent" });
  await openNav(page);
  await tenancy.click();
  await expect(page.getByRole("heading", { name: "Tenancy deposit not returned" })).toBeVisible();
  await composer.fill("Private tenancy draft");
  await openNav(page);
  await laptop.click();
  await expect(page.getByRole("heading", { name: "Faulty laptop refund" })).toBeVisible();
  await expect(composer).toHaveValue("");
  await composer.fill("Laptop receipt");

  // Hold one fixture response until both selections have occurred.
  const release = await page.evaluateHandle(async () => {
    const source = "/src/lib/api.ts";
    const { api } = await import(source);
    const original = api.summary.bind(api);
    let resume!: () => void;
    let settled!: () => void;
    const completed = new Promise<void>(resolve => { settled = resolve; });
    const pending = new Promise<void>(resolve => { resume = resolve; });
    api.summary = async (id: string) => {
      if (id === "m-1") await pending;
      const summary = await original(id);
      if (id === "m-1") settled();
      return summary;
    };
    return async () => {
      resume();
      await completed;
      await new Promise(requestAnimationFrame);
    };
  });
  await openNav(page);
  await tenancy.click();
  await openNav(page);
  await laptop.click();
  await expect(composer).toHaveValue("Laptop receipt");
  await release.evaluate(resume => resume());
  await expect(page.getByRole("heading", { name: "Faulty laptop refund" })).toBeVisible();
  await expect(composer).toHaveValue("Laptop receipt");
  await openNav(page);
  await tenancy.click();
  await expect(page.getByRole("heading", { name: "Tenancy deposit not returned" })).toBeVisible();
  await expect(composer).toHaveValue("Private tenancy draft");
});
