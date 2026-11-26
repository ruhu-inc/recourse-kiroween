import assert from "node:assert/strict";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const { ToastProvider, useToast } = loadSource("../src/components/Toast.tsx");
const textOf = (node) => Array.isArray(node) ? node.map(textOf).join(" ")
  : typeof node === "string" ? node : (node?.children ?? []).map(textOf).join(" ");

function render() {
  let notify;
  const Capture = () => { notify = useToast(); return null; };
  let view;
  TestRenderer.act(() => {
    view = TestRenderer.create(React.createElement(ToastProvider, null, React.createElement(Capture)));
  });
  return { view, notify: (t) => TestRenderer.act(() => notify(t)) };
}

test("a successful upload clears the earlier refusal, other errors stay", () => {
  // On 2026-11-26 a refused .txt stayed on screen after a .docx was added.
  const { view, notify } = render();
  notify({ tone: "error", title: "note.txt was not added", message: "Recourse accepts PDF.", group: "upload" });
  notify({ tone: "error", title: "Sign-in failed", message: "Try again." });
  assert.match(textOf(view.toJSON()), /note\.txt was not added/);
  notify({ tone: "success", message: "note.docx added to this matter.", group: "upload" });
  const text = textOf(view.toJSON());
  assert.doesNotMatch(text, /note\.txt was not added/);
  assert.match(text, /Sign-in failed/);
  assert.match(text, /note\.docx added/);
  view.unmount();
});

test("a second refusal does not clear the first", () => {
  const { view, notify } = render();
  notify({ tone: "error", title: "a.txt was not added", message: "Recourse accepts PDF (a).", group: "upload" });
  notify({ tone: "error", title: "b.txt was not added", message: "Recourse accepts PDF (b).", group: "upload" });
  const text = textOf(view.toJSON());
  assert.match(text, /a\.txt/);
  assert.match(text, /b\.txt/);
  view.unmount();
});
