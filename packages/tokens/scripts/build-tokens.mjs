// Generates packages/tokens/src/tokens.ts from the web design tokens
// (frontend/src/design/tokens.css), the single source of truth. The mobile
// apps can't read CSS custom properties, so each light-dark() pair becomes a
// value in a light and a dark palette, and rem sizes become pixels.
//
//   node packages/tokens/scripts/build-tokens.mjs          write the file
//   node packages/tokens/scripts/build-tokens.mjs --check  fail if it is stale
import { readFileSync, writeFileSync } from "node:fs";

const SOURCE = new URL("../../../frontend/src/design/tokens.css", import.meta.url);
const TARGET = new URL("../src/tokens.ts", import.meta.url);
const ROOT_PX = 16;

export function parseDeclarations(css) {
  const body = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const map = new Map();
  for (const match of body.matchAll(/--([a-z0-9-]+)\s*:\s*([^;]+);/gi)) {
    map.set(match[1], match[2].replace(/\s+/g, " ").trim());
  }
  return map;
}

// Splits "a, b" at the top-level comma (ignoring commas inside parentheses).
function splitTopLevel(args) {
  let depth = 0;
  for (let i = 0; i < args.length; i += 1) {
    const c = args[i];
    if (c === "(") depth += 1;
    else if (c === ")") depth -= 1;
    else if (c === "," && depth === 0) return [args.slice(0, i).trim(), args.slice(i + 1).trim()];
  }
  return [args.trim()];
}

// Replaces each fn(...) call, innermost-safe, using balanced parentheses.
function replaceCalls(value, fn, replace) {
  let out = value;
  for (;;) {
    const start = out.indexOf(`${fn}(`);
    if (start < 0) return out;
    let depth = 0;
    let end = start + fn.length;
    for (; end < out.length; end += 1) {
      if (out[end] === "(") depth += 1;
      else if (out[end] === ")" && --depth === 0) break;
    }
    const inner = out.slice(start + fn.length + 1, end);
    out = out.slice(0, start) + replace(inner) + out.slice(end + 1);
  }
}

export function resolveValue(map, value, mode, seen = new Set()) {
  let out = replaceCalls(value, "light-dark", (inner) => {
    const [light, dark] = splitTopLevel(inner);
    return mode === "dark" ? dark : light;
  });
  out = replaceCalls(out, "var", (inner) => {
    const [name, fallback] = splitTopLevel(inner);
    const key = name.replace(/^--/, "");
    if (seen.has(key)) throw new Error(`token cycle at --${key}`);
    const raw = map.get(key) ?? fallback;
    if (raw === undefined) throw new Error(`unknown token --${key}`);
    return resolveValue(map, raw, mode, new Set([...seen, key]));
  });
  return out;
}

// React Native reads hex and rgba(r, g, b, a); the CSS uses rgb(r g b / a).
export function nativeColor(value) {
  if (/^#[0-9a-f]{3,8}$/i.test(value)) return value.toLowerCase();
  const rgb = value.match(/^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)\s*(?:[/,]\s*([\d.]+%?))?\s*\)$/i);
  if (!rgb) return null;
  const [, r, g, b, a] = rgb;
  if (a === undefined) return `rgb(${r}, ${g}, ${b})`;
  const alpha = a.endsWith("%") ? Number(a.slice(0, -1)) / 100 : Number(a);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function px(value) {
  const m = value.match(/^(-?[\d.]+)(rem|px)$/);
  if (!m) return null;
  return m[2] === "rem" ? Number(m[1]) * ROOT_PX : Number(m[1]);
}

// "text-muted" -> "textMuted"; a fractional step "1-5" -> "1.5".
const camel = (name) => /^\d+-\d+$/.test(name)
  ? name.replace("-", ".")
  : name.replace(/-([a-z0-9])/g, (_, c) => c.toUpperCase());

// Colours both apps use by name: the semantic layer, the component colours
// and the glow hues. Primitives (ink-*, teal-*, ...) stay private to the CSS.
const COLOR = /^(color-|bubble-(?!radius)|source-chip-|presence-|avatar-(\d|own|shine)|glow-)/;
const SIZES = { text: "text-", space: "space-", radius: "radius-", control: "control-", avatar: "avatar-", borderWidth: "border-width" };

export function buildTokens(css) {
  const map = parseDeclarations(css);
  const colors = { light: {}, dark: {} };
  const skipped = [];
  const sizes = Object.fromEntries(Object.keys(SIZES).map((k) => [k, {}]));
  const layout = {};
  const leading = {};
  const weight = {};
  const duration = {};
  const fonts = {};
  for (const name of map.keys()) {
    if (COLOR.test(name)) {
      const key = camel(name.replace(/^color-/, ""));
      const light = nativeColor(resolveValue(map, map.get(name), "light"));
      const dark = nativeColor(resolveValue(map, map.get(name), "dark"));
      if (light && dark) {
        colors.light[key] = light;
        colors.dark[key] = dark;
      } else if (!/^avatar-light$/.test(name)) {
        skipped.push(name);
      }
      continue;
    }
    const value = resolveValue(map, map.get(name), "light");
    const group = Object.entries(SIZES).find(([, prefix]) => name.startsWith(prefix));
    if (group && px(value) !== null) {
      const rest = name.slice(group[1].length).replace(/^-/, "");
      sizes[group[0]][rest === "" ? "default" : camel(rest)] = px(value);
    } else if (name.startsWith("leading-")) leading[camel(name.slice(8))] = Number(value);
    else if (name.startsWith("weight-")) weight[camel(name.slice(7))] = value;
    else if (name.startsWith("duration-")) duration[camel(name.slice(9))] = Number(value.replace(/ms$/, ""));
    else if (name.startsWith("font-")) fonts[camel(name.slice(5))] = value.split(",")[0].replace(/"/g, "").trim();
    else if (name === "bubble-radius" && px(value) !== null) sizes.radius.bubble = px(value);
    else if (/-width$/.test(name) && px(value) !== null) layout[camel(name.replace(/-width$/, ""))] = px(value);
  }
  return { colors, sizes, layout, leading, weight, duration, fonts, skipped };
}

export function renderTokens(tokens) {
  const json = (v) => JSON.stringify(v, null, 2);
  const { colors, sizes, layout, leading, weight, duration, fonts, skipped } = tokens;
  return `// Generated from frontend/src/design/tokens.css by
// packages/tokens/scripts/build-tokens.mjs. Do not edit: change the CSS and
// run the script. Sizes are pixels (1rem = ${ROOT_PX}px); durations are ms.
// Not carried over (no native equivalent): shadows, gradients, easing curves,
// z-index layers${skipped.length ? ` and ${skipped.map((s) => `--${s}`).join(", ")}` : ""}.

export const colors = ${json(colors)} as const;

export type ColorScheme = keyof typeof colors;
export type ColorToken = keyof typeof colors.light;

export const text = ${json(sizes.text)} as const;
export const space = ${json(sizes.space)} as const;
export const radius = ${json(sizes.radius)} as const;
export const control = ${json(sizes.control)} as const;
export const avatar = ${json(sizes.avatar)} as const;
export const borderWidth = ${json(sizes.borderWidth)} as const;
// Widths of the web layout's columns, for tablets and wide screens.
export const layout = ${json(layout)} as const;
export const leading = ${json(leading)} as const;
export const weight = ${json(weight)} as const;
export const duration = ${json(duration)} as const;
export const fonts = ${json(fonts)} as const;
`;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const output = renderTokens(buildTokens(readFileSync(SOURCE, "utf8")));
  if (process.argv.includes("--check")) {
    let current = "";
    try { current = readFileSync(TARGET, "utf8"); } catch { /* missing */ }
    if (current !== output) {
      console.error("packages/tokens/src/tokens.ts is out of date: run node packages/tokens/scripts/build-tokens.mjs");
      process.exit(1);
    }
  } else {
    writeFileSync(TARGET, output);
  }
}
