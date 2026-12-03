import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

// The account row and menu at the bottom of the menu.
const require = createRequire(import.meta.url);
const identity = loadSource("../src/lib/identity.ts");

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (typeof node === "object" && node.children) return textOf(node.children);
  return "";
}

function render(props, who) {
  const { AccountMenu } = loadSource("../src/components/AccountMenu.tsx", (id) => {
    if (id === "../lib/identity") return { ...identity, useIdentity: () => who };
    return require(id);
  });
  let root;
  act(() => { root = TestRenderer.create(React.createElement(AccountMenu, props)); });
  return root;
}

test("initials come from the name, or from the email when there's no name", () => {
  assert.equal(identity.initials("Ijidai Lassa", null), "IL");
  assert.equal(identity.initials(null, "ada.obi@example.com"), "AO");
  assert.equal(identity.initials(null, null), "?");
});

test("the account row shows who is signed in, and its menu holds settings, usage, memory, practice, help and sign out", () => {
  const calls = [];
  const who = { name: "Ijidai Lassa", email: "ijidai@example.com", imageUrl: null, signOut: () => calls.push("signOut") };
  const root = render({
    role: "personal", agentName: "Ada",
    onOpenSettings: () => calls.push("settings"), onOpenBudgets: () => calls.push("budgets"),
    onOpenMemory: () => calls.push("memory"), onSwitchRole: (r) => calls.push(`role:${r}`),
  }, who);
  const row = root.root.findByProps({ className: "account-row" });
  assert.match(textOf(row.children), /IL.*Ijidai Lassa.*Personal account/);
  assert.equal(row.props["aria-expanded"], false);

  act(() => row.props.onClick());
  const menu = root.root.findByProps({ role: "menu" });
  const labels = root.root.findAll((n) => n.props.role === "menuitem").map((n) => textOf(n.children));
  assert.match(textOf(menu.children), /ijidai@example\.com/);
  assert.deepEqual(labels, ["Settings", "Usage and Budgets", "What Ada Remembers", "Set Up Your Practice",
    "Help and Coverage", "Sign Out"]);
  // Only English is offered, so there's no Language item yet.
  assert.equal(labels.includes("Language"), false);

  const click = (label) => {
    const item = root.root.findAll((n) => n.props.role === "menuitem").find((n) => textOf(n.children) === label);
    act(() => item.props.onClick());
  };
  click("Settings");
  assert.equal(root.root.findAll((n) => n.props.role === "menu").length, 0, "the menu closes");
  act(() => row.props.onClick());
  // Setting up a practice asks first (manual test B4): Not Now changes nothing.
  click("Set Up Your Practice");
  assert.match(textOf(root.root.findByProps({ role: "menu" }).children), /Set Up a Practice\?/);
  click("Not Now");
  assert.deepEqual(calls, ["settings"]);
  click("Set Up Your Practice");
  click("Set Up Practice");
  act(() => row.props.onClick());
  click("Sign Out");
  assert.deepEqual(calls, ["settings", "role:professional", "signOut"]);
});

test("an unnamed agent reads as Your Agent in the menu", () => {
  for (const agentName of [undefined, "Personal agent"]) {
    const root = render({ role: "personal", agentName, onOpenMemory: () => {} },
      { name: "A", email: null, imageUrl: null, signOut: null });
    act(() => root.root.findByProps({ className: "account-row" }).props.onClick());
    const labels = root.root.findAll((n) => n.props.role === "menuitem").map((n) => textOf(n.children));
    assert.ok(labels.includes("What Your Agent Remembers"), labels.join(" | "));
  }
});

test("Help and Coverage opens a panel with the coverage and the policies, and Back returns", () => {
  const root = render({ role: "professional", coverage: { jurisdictions: ["England & Wales"], note: "Reviewed sources only." } },
    { name: null, email: null, imageUrl: null, signOut: null });
  const row = root.root.findByProps({ className: "account-row" });
  assert.match(textOf(row.children), /Personal account and practice/);
  act(() => row.props.onClick());
  const items = () => root.root.findAll((n) => n.props.role === "menuitem");
  assert.equal(items().some((n) => textOf(n.children) === "Sign Out"), false, "no sign-out without one");
  act(() => items().find((n) => textOf(n.children) === "Help and Coverage").props.onClick());
  const panel = textOf(root.root.findByProps({ role: "menu" }).children);
  assert.match(panel, /England & Wales/);
  assert.match(panel, /Privacy policy/);
  assert.match(panel, /Terms of service/);
  act(() => items().find((n) => textOf(n.children) === "Back").props.onClick());
  assert.ok(items().some((n) => textOf(n.children) === "Settings"));
});

test("a signed-out visitor's Language row stays hidden while only English is offered", () => {
  const root = render({ mode: "language" }, { name: null, email: null, imageUrl: null, signOut: null });
  assert.equal(root.toJSON(), null);
});
