// The mobile apps' design tokens are generated from the web's tokens.css.
// They must be regenerated whenever the CSS changes, and convert faithfully.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const script = fileURLToPath(new URL("../../packages/tokens/scripts/build-tokens.mjs", import.meta.url));
const { buildTokens, nativeColor, parseDeclarations, resolveValue } = await import(script);
const css = readFileSync(new URL("../src/design/tokens.css", import.meta.url), "utf8");

test("generated mobile tokens match tokens.css", () => {
  assert.doesNotThrow(() => execFileSync(process.execPath, [script, "--check"], { stdio: "pipe" }),
    "packages/tokens/src/tokens.ts is stale: run node packages/tokens/scripts/build-tokens.mjs");
});

test("every themed colour has a light and a dark value React Native can read", () => {
  const { colors, skipped } = buildTokens(css);
  assert.deepEqual(skipped, []);
  assert.deepEqual(Object.keys(colors.dark), Object.keys(colors.light));
  for (const scheme of ["light", "dark"]) {
    for (const [name, value] of Object.entries(colors[scheme])) {
      assert.match(value, /^(#[0-9a-f]{3,8}|rgba?\([\d., ]+\))$/, `${scheme}.${name} = ${value}`);
    }
  }
  // The page is white in light mode and ink-950 in dark (docs/design-system.md).
  assert.equal(colors.light.bg, "#ffffff");
  assert.equal(colors.dark.bg, "#111111");
});

test("light-dark pairs and nested var() resolve per scheme", () => {
  const map = parseDeclarations(":root { --a: #111; --b: #eee; --c: light-dark(var(--a), var(--b)); }");
  assert.equal(resolveValue(map, map.get("c"), "light"), "#111");
  assert.equal(resolveValue(map, map.get("c"), "dark"), "#eee");
  assert.equal(nativeColor("rgb(0 0 0 / 0.36)"), "rgba(0, 0, 0, 0.36)");
  assert.equal(nativeColor("linear-gradient(red, blue)"), null);
});

test("sizes are pixels and keep the 44px touch target", () => {
  const { sizes } = buildTokens(css);
  assert.equal(sizes.control.lg, 44);
  assert.equal(sizes.text.lg, 17);
  assert.equal(sizes.space["1.5"], 6);
});
