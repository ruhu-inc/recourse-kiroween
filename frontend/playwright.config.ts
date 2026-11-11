// Browser tests against the design preview (preview.html + fixtures): an
// accessibility scan (axe-core, WCAG 2.1 AA), keyboard flows and visual
// regression screenshots. Uses the installed Google Chrome, so no browser
// download is needed. Run: npm run test:e2e   Update screenshots: npm run test:visual:update
import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  // Screenshots differ by OS font rendering, so each platform keeps its own set.
  snapshotPathTemplate: "{testDir}/__screenshots__/{platform}/{projectName}/{arg}{ext}",
  fullyParallel: true,
  reporter: [["list"]],
  use: {
    baseURL: "http://localhost:5181",
    channel: "chrome",
    locale: "en-GB",
    timezoneId: "Europe/London",
  },
  expect: {
    toHaveScreenshot: { maxDiffPixelRatio: 0.01, animations: "disabled", caret: "hide" },
  },
  projects: [
    { name: "desktop", use: { viewport: { width: 1440, height: 900 } } },
    { name: "phone", use: { viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true } },
  ],
  webServer: {
    command: "npx vite --port 5181 --strictPort",
    url: "http://localhost:5181/preview.html",
    reuseExistingServer: !process.env.CI,
  },
});
