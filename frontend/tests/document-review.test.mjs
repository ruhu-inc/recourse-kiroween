import assert from "node:assert/strict";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { createRequire } from "node:module";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);

// The review screen renders into document.body; the test renders it in place.
const { DocumentReview, segmentText, pageLabel } = loadSource("../src/components/DocumentReview.tsx", (id) =>
  id === "react-dom" ? { createPortal: (node) => node } : (id === "../lib/api" ? { api: {} } : require(id)));

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  return node.children ? textOf(node.children) : "";
}

const TEXT = "4.1 Rent is £1,250.\n4.2 Deposit is £1,450.\n4.5 Protect it within 30 days.";
const at = (id, part, extra = {}) => {
  const start = TEXT.indexOf(part);
  return { anchor_id: id, start, end: start + part.length, page: 3, printed_page_label: null, in_text: true, ...extra };
};

test("the text is cut into plain and highlighted runs; bad or overlapping points are skipped", () => {
  const anchors = [
    at("b", "4.5 Protect it within 30 days."),
    at("a", "4.2 Deposit is £1,450."),
    at("overlap", "Deposit is"),
    { anchor_id: "past", start: 5, end: 9999, page: 1, printed_page_label: null, in_text: true },
    at("cut", "4.1 Rent", { in_text: false }),
  ];
  const segs = segmentText(TEXT, anchors);
  assert.equal(segs.map((s) => s.text).join(""), TEXT);
  assert.deepEqual(segs.filter((s) => s.anchorId).map((s) => s.anchorId), ["a", "b"]);
  assert.equal(pageLabel({ page: 3, printed_page_label: null }), "Page 3");
  assert.equal(pageLabel({ page: 3, printed_page_label: "iv" }), "Page iv");
  assert.equal(pageLabel(undefined), null);
});

function client(calls) {
  const facts = {
    d1: [
      { id: "f1", anchor_id: "a", assertion: "The deposit is £1,450.", assertion_kind: "observation", state: "candidate", uncertainty: null, revision: 1 },
      { id: "f2", anchor_id: "b", assertion: "It must be protected within 30 days.", assertion_kind: "observation", state: "candidate", uncertainty: "No scheme is named.", revision: 1 },
    ],
    d2: [],
  };
  return {
    documentText: async (_m, id) => {
      calls.push(["text", id]);
      return { document_id: id, version_id: "v", page_count: 3, text: TEXT, truncated: false, ocr_unverified: false,
        anchors: [at("a", "4.2 Deposit is £1,450."), at("b", "4.5 Protect it within 30 days.")] };
    },
    documentFacts: async (_m, id) => { calls.push(["facts", id]); return { facts: facts[id] }; },
    decideDocumentFact: async (_m, factId, decision) => {
      calls.push([decision, factId]);
      const f = facts.d1.find((x) => x.id === factId);
      return { ...f, state: decision === "confirm" ? "confirmed" : "rejected" };
    },
  };
}
const button = (r, name) => r.root.findAll((n) => n.type === "button" && textOf(n.children).startsWith(name))[0];

test("one screen shows the text with points marked, confirms all at once and moves to the next document", async () => {
  const calls = [];
  let changed = 0;
  let r;
  await act(async () => {
    r = TestRenderer.create(React.createElement(DocumentReview, {
      matterId: "m-1", startId: "d1", onClose() {}, onChanged: () => { changed += 1; }, client: client(calls),
      documents: [{ id: "d1", name: "Lease.pdf", details: "PDF · 3 pages" }, { id: "d2", name: "Letter.pdf", details: "PDF" }],
    }));
  });
  let text = textOf(r.toJSON());
  assert.match(text, /Lease\.pdf/);
  assert.match(text, /Document 1 of 2/);
  assert.match(text, /What Your Agent Found/);
  assert.match(text, /No scheme is named\./);
  assert.equal(r.root.findAllByType("mark").length, 2);
  assert.match(textOf(button(r, "Show in document").children), /Page 3/);

  await act(async () => { await button(r, "Confirm All Points (2)").props.onClick(); });
  assert.deepEqual(calls.filter((c) => c[0] === "confirm").map((c) => c[1]), ["f1", "f2"]);
  assert.equal(changed, 1);
  text = textOf(r.toJSON());
  assert.match(text, /Every point in this document has an answer/);
  assert.equal(button(r, "Confirm All Points"), undefined);

  await act(async () => { button(r, "Next Document").props.onClick(); });
  text = textOf(r.toJSON());
  assert.match(text, /Letter\.pdf/);
  assert.match(text, /Document 2 of 2/);
  assert.match(text, /Nothing to confirm from this document/);
  assert.equal(button(r, "Next Document"), undefined);
  r.unmount();
});

test("a point can be rejected on its own and is shown as not used", async () => {
  const calls = [];
  let r;
  await act(async () => {
    r = TestRenderer.create(React.createElement(DocumentReview, {
      matterId: "m-1", startId: "d1", onClose() {}, client: client(calls),
      documents: [{ id: "d1", name: "Lease.pdf", details: "PDF" }],
    }));
  });
  await act(async () => { await button(r, "Reject").props.onClick(); });
  assert.deepEqual(calls.at(-1), ["reject", "f1"]);
  assert.match(textOf(r.toJSON()), /Rejected, not used/);
  assert.match(textOf(button(r, "Confirm All Points").children), /\(1\)/);
  r.unmount();
});
