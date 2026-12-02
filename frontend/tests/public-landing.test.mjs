import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const entry = loadSource("../src/lib/entry.ts");

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (typeof node === "object" && node.children) return textOf(node.children);
  return "";
}
const button = (root, label) => root.findAllByType("button").find((b) => textOf(b).includes(label));

function loadLanding(saved) {
  return loadSource("../src/components/PublicLanding.tsx", (id) => {
    if (id === "../lib/api") return { publicCoverage: async () => { throw new Error("not used"); } };
    if (id === "../lib/accountRole") return { saveRole: (role) => saved.push(role) };
    return require(id);
  }).PublicLanding;
}

test("entry links: only known paths are read, and setting one keeps the hash", () => {
  assert.equal(entry.entryFromLink("?start=directory"), "directory");
  assert.equal(entry.entryFromLink("?start=practice&x=1"), "practice");
  assert.equal(entry.entryFromLink("?start=admin"), null);
  assert.equal(entry.entryFromLink(""), null);
  assert.equal(entry.withEntry("https://x.test/?a=1#/sign-in", "chat"), "/?a=1&start=chat#/sign-in");
  assert.equal(entry.withEntry("https://x.test/?start=chat", null), "/");
});

test("landing: shows guidance, three ways in and coverage without signing in", async () => {
  const saved = [];
  const PublicLanding = loadLanding(saved);
  const chosen = [];
  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(React.createElement(PublicLanding, {
      signIn: React.createElement("div", { id: "auth-card" }, "SIGN_IN_CARD"),
      onChoose: (p) => chosen.push(p),
      loadCoverage: async () => ({ jurisdictions: ["England & Wales"], topics: [], languages: ["en"], note: "Reviewed for housing." }),
    }));
  });
  const text = textOf(renderer.toJSON());
  for (const part of ["Describe a problem", "Find a lawyer", "Join as a lawyer or firm", "England & Wales", "English", "Reviewed for housing."]) {
    assert.ok(text.includes(part), `missing ${part}`);
  }
  assert.ok(!text.includes("SIGN_IN_CARD"), "sign-in card waits for a chosen path");

  await act(async () => { button(renderer.root, "Set up my practice").props.onClick(); });
  assert.deepEqual(saved, ["professional"]);
  assert.deepEqual(chosen, ["practice"]);
  assert.ok(textOf(renderer.toJSON()).includes("SIGN_IN_CARD"));

  await act(async () => { button(renderer.root, "Back").props.onClick(); });
  assert.deepEqual(chosen, ["practice", null]);
  assert.ok(!textOf(renderer.toJSON()).includes("SIGN_IN_CARD"));
});

test("landing: coverage failure is said plainly, and a handle opens its public page", async () => {
  const PublicLanding = loadLanding([]);
  const opened = [];
  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(React.createElement(PublicLanding, {
      signIn: null, onChoose: () => {},
      loadCoverage: async () => { throw new Error("down"); },
      openProfile: (p) => opened.push(p),
    }));
  });
  assert.ok(textOf(renderer.toJSON()).includes("Coverage is unavailable right now"));
  const input = renderer.root.findByType("input");
  const form = renderer.root.findByType("form");
  await act(async () => { input.props.onChange({ target: { value: "x" } }); });
  await act(async () => { form.props.onSubmit({ preventDefault() {} }); });
  assert.deepEqual(opened, []);
  assert.ok(textOf(renderer.toJSON()).includes("at least 3 characters"));
  await act(async () => { input.props.onChange({ target: { value: "@Amara-Okafor" } }); });
  await act(async () => { form.props.onSubmit({ preventDefault() {} }); });
  assert.deepEqual(opened, ["/@amara-okafor"]);
});
