import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const { FactsPanel } = loadSource("../src/components/FactsPanel.tsx");
const fact = (id, key, value, extra = {}) => ({ id, key, value, version: 1, controlled_key: true,
  source_quote: null, ...extra });
const button = (view, name) => view.root.findAllByType("button")
  .find((n) => n.children.join("") === name);

function mount(props = {}) {
  const calls = [];
  let view;
  TestRenderer.act(() => { view = TestRenderer.create(React.createElement(FactsPanel, {
    confirmed: [fact("f1", "employer", "Acme")],
    candidates: [fact("f2", "role", "Engineer", { source_quote: "I am an engineer" })],
    notice: null,
    onConfirm: async (f) => { calls.push(["confirm", f.id]); },
    onReject: async (f) => { calls.push(["reject", f.id]); },
    onCorrect: async (f, value) => { calls.push(["correct", f.id, value]); },
    ...props,
  })); });
  return { view, calls };
}

test("the facts sheet opens, closes and still confirms a suggested fact", async () => {
  let closed = 0;
  const { view, calls } = mount({ open: true, onClose: () => { closed += 1; }, error: "Could not save" });
  try {
    const panel = view.root.findByProps({ id: "matter-facts" });
    assert.equal(panel.props.className, "facts-panel open");
    assert.match(view.root.findByProps({ role: "alert" }).children.join(""), /Could not save/);
    await TestRenderer.act(async () => button(view, "Confirm").props.onClick());
    assert.deepEqual(calls, [["confirm", "f2"]]);
    await TestRenderer.act(async () => button(view, "Back to conversation").props.onClick());
    await TestRenderer.act(async () => panel.props.onKeyDown({ key: "Escape" }));
    assert.equal(closed, 2);
  } finally { TestRenderer.act(() => view.unmount()); }
});

test("a closed panel keeps the column class and shows no sheet-only error", () => {
  const { view } = mount();
  try {
    assert.equal(view.root.findByProps({ id: "matter-facts" }).props.className, "facts-panel");
    assert.equal(view.root.findAllByProps({ role: "alert" }).length, 0);
    assert.equal(button(view, "Back to conversation"), undefined);
  } finally { TestRenderer.act(() => view.unmount()); }
});

test("narrow screens can open the facts panel instead of losing it", () => {
  const css = readFileSync(new URL("../src/styles.css", import.meta.url), "utf8");
  const narrow = css.slice(css.indexOf("@media (max-width: 860px)"));
  const block = narrow.slice(0, narrow.indexOf("\n}\n"));
  assert.match(block, /\.facts-panel\.open\s*\{[^}]*display:\s*block/);
  assert.match(block, /\.facts-toggle\s*\{[^}]*display:\s*inline/);
});

test("facts awaiting confirmation come before confirmed facts, with readable names", () => {
  const { view } = mount({ confirmed: [fact("f1", "tenancy_end_date", "31 August")] });
  try {
    const keys = view.root.findAll((n) => n.props.className === "fact-key")
      .map((n) => n.children.filter((c) => typeof c === "string").join(""));
    assert.deepEqual(keys, ["Role", "Tenancy End Date"], "fact names are labels, in Title Case");
  } finally { TestRenderer.act(() => view.unmount()); }
});
