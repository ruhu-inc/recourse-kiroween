import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const { DocumentPane, clampReadingWidth, READING_WIDTH } = loadSource("../src/components/DocumentPane.tsx", (id) =>
  id === "../lib/api" ? { api: {} } : require(id));

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  return node.children ? textOf(node.children) : "";
}

const TEXT = "4.2 Deposit is £1,450.\n4.5 Protect it within 30 days.";
const anchor = (id, part) => {
  const start = TEXT.indexOf(part);
  return { anchor_id: id, start, end: start + part.length, page: 1, printed_page_label: null, in_text: true };
};
const client = (calls) => ({
  inspectAnchor: async (_m, id) => { calls.push(["inspect", id]); return { anchor: { document_id: "d1" } }; },
  documentText: async (_m, id) => {
    calls.push(["text", id]);
    return { document_id: id, version_id: "v1", page_count: 9, text: TEXT, truncated: false, ocr_unverified: false,
      anchors: [anchor("a", "4.2 Deposit is £1,450."), anchor("b", "4.5 Protect it within 30 days.")] };
  },
});

test("the width stays readable and leaves room for the chat", () => {
  assert.equal(clampReadingWidth(100, 1600), READING_WIDTH.min);
  assert.equal(clampReadingWidth(5000, 3000), READING_WIDTH.max);
  // A 1280px window keeps the chat at least 26rem wide beside the sidebar.
  assert.equal(clampReadingWidth(900, 1280), 1280 - 256 - 416);
});

test("a citation opens its document with the cited passage marked", async () => {
  const calls = [];
  let r;
  await act(async () => {
    r = TestRenderer.create(React.createElement(DocumentPane, {
      matterId: "m-1", target: { anchorId: "b" }, width: 560, onResize() {}, onClose() {}, client: client(calls),
    }));
  });
  assert.deepEqual(calls, [["inspect", "b"], ["text", "d1"]]);
  // Only the cited passage is marked, not every block of the document.
  const marks = r.root.findAllByType("mark");
  assert.equal(marks.length, 1);
  assert.equal(marks[0].props["data-anchor"], "b");
  assert.equal(marks[0].props.className, "active");
  assert.match(textOf(r.toJSON()), /9 pages/);
  r.unmount();
});

test("the resize handle moves by arrow keys and reports its value", async () => {
  const sizes = [];
  let r;
  await act(async () => {
    r = TestRenderer.create(React.createElement(DocumentPane, {
      matterId: "m-1", target: { documentId: "d1" }, width: 560, onResize: (px) => sizes.push(px), onClose() {}, client: client([]),
    }));
  });
  const handle = r.root.findByProps({ role: "separator" });
  assert.equal(handle.props["aria-valuenow"], 560);
  const key = (k) => act(() => handle.props.onKeyDown({ key: k, preventDefault() {} }));
  await key("ArrowLeft");
  await key("ArrowRight");
  await key("Home");
  assert.deepEqual(sizes.slice(0, 2), [600, 520]);
  assert.equal(sizes[2], READING_WIDTH.min);
  r.unmount();
});
