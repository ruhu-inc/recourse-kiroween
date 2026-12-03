import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);

function loadAnchorViewer(api) {
  return loadSource("../src/components/AnchorViewer.tsx", (id) => {
    if (id === "../lib/api") return { api };
    return require(id);
  });
}

function loadReviewScopePicker(api) {
  const docNames = loadSource("../src/lib/documentNames.ts", (id) => require(id));
  return loadSource("../src/components/ReviewScopePicker.tsx", (id) => {
    if (id === "../lib/api") return { api };
    if (id === "../lib/documentNames") return docNames;
    return require(id);
  });
}

function makeDoc(id, versionId, overrides = {}) {
  return {
    id,
    matter_id: "m1",
    state: "active",
    revision: 1,
    current_version_id: versionId,
    versions: [
      {
        id: versionId,
        state: "ready",
        state_reason: null,
        detected_type: "pdf",
        size_bytes: 2048,
        page_count: 5,
        sha256: "a".repeat(64),
        uploaded_at: "2026-11-19T00:00:00Z",
        supersedes_id: null,
        superseded: false,
        retention_state: "retained",
        model_eligible: true,
        extraction: null,
        ...overrides,
      },
    ],
  };
}

test("AnchorViewer renders verified quote, locator, reading label and OCR label", async () => {
  const calls = [];
  const { AnchorViewer } = loadAnchorViewer({
    inspectAnchor: async (matterId, anchorId) => {
      calls.push([matterId, anchorId]);
      return {
        anchor: {
          id: anchorId,
          matter_id: matterId,
          document_id: "d1",
          document_version_id: "v1",
          extraction_version_id: "e1",
          reading_version_ids: ["r1"],
          locator: {
            block_kind: "paragraph",
            block_ref: "p4",
            page: 3,
            printed_page_label: "3",
            bbox: null,
            byte_start: 0,
            byte_end: 34,
          },
          quote: "Either party may terminate on 30d.",
          quote_hash: "h".repeat(64),
          extraction_status: "partial",
          ocr_label: "ocr_text_unverified",
          reading_label: "proposed_insertion",
        },
      };
    },
  });

  let closed = false;
  let renderer;
  await TestRenderer.act(async () => {
    renderer = TestRenderer.create(
      React.createElement(AnchorViewer, {
        matterId: "m1",
        anchorId: "anc_42",
        onClose: () => {
          closed = true;
        },
      }),
    );
  });
  try {
    assert.deepEqual(calls, [["m1", "anc_42"]]);
    const tree = JSON.stringify(renderer.toJSON());
    assert.match(tree, /Either party may terminate on 30d\./);
    assert.match(tree, /Page 3 · p4/);
    assert.match(tree, /Proposed insertion/);
    assert.match(tree, /Partial extraction/);
    assert.match(tree, /Unverified OCR text/);

    const closeBtn = renderer.root.findByType("button");
    await TestRenderer.act(async () => {
      closeBtn.props.onClick();
    });
    assert.equal(closed, true);
  } finally {
    await TestRenderer.act(async () => renderer.unmount());
  }
});

test("AnchorViewer shows neutral error when anchor is unavailable (404)", async () => {
  const { AnchorViewer } = loadAnchorViewer({
    inspectAnchor: async () => {
      throw new Error("404");
    },
  });
  let renderer;
  await TestRenderer.act(async () => {
    renderer = TestRenderer.create(
      React.createElement(AnchorViewer, {
        matterId: "m1",
        anchorId: "missing_anc",
        onClose: () => {},
      }),
    );
  });
  try {
    const tree = JSON.stringify(renderer.toJSON());
    assert.match(tree, /no longer available/);
  } finally {
    await TestRenderer.act(async () => renderer.unmount());
  }
});

test("Ask About These Documents answers from the documents, keeps failed questions with their reason, and never starts legal research", async () => {
  const askCalls = [];
  const scopeCalls = [];
  let attempt = 0;
  let listed = [
    { id: "q_old", purpose: "question", state: "failed", error_code: "usage_limit_reached",
      question: "When does it end?", document_version_ids: ["v1"], result: null },
  ];
  const client = {
    listDocumentQuestions: async () => ({ questions: listed }),
    askDocuments: async (matterId, body) => {
      attempt++;
      askCalls.push([matterId, body]);
      if (attempt === 1) throw new Error("temporary failure");
      const row = {
        id: "q_new", purpose: "question", state: "done", error_code: null,
        question: body.question, document_version_ids: body.document_version_ids,
        result: {
          answer: "The deposit is 500,000 naira.", found_in_documents: true,
          quotes: [{ document_id: "d1", version_id: "v1", quote: "a deposit of 500,000 naira", start: 3, end: 29 }],
          limits: ["quotes_not_found"], cut_short_document_ids: [],
        },
      };
      listed = [row, ...listed];
      return { question: row };
    },
  };
  const { ReviewScopePicker } = loadReviewScopePicker({
    createReviewScope: async (matterId, body) => { scopeCalls.push([matterId, body]); return { review_scope: { id: "s1" } }; },
    startResearch: async () => { throw new Error("must not start research"); },
  });

  const btnText = (b) => JSON.stringify(b.children);
  let renderer;
  await TestRenderer.act(async () => {
    renderer = TestRenderer.create(
      React.createElement(ReviewScopePicker, {
        matterId: "m1",
        documents: [makeDoc("d1", "v1"), makeDoc("d2", "v2", { model_eligible: false, state: "quarantined" })],
        availableContractSetId: "cs_1",
        client,
        pollIntervalMs: 0,
      }),
    );
  });
  try {
    let tree = JSON.stringify(renderer.toJSON());
    assert.match(tree, /Ask About These Documents/);
    // A failed question stays listed, with why, and can be asked again.
    assert.match(tree, /When does it end\?/);
    assert.match(tree, /usage limit/);
    assert.ok(renderer.root.findAllByType("button").find((b) => btnText(b).includes("Ask Again")));

    const input = renderer.root.findAllByType("input").find((i) => i.props.type === "text");
    await TestRenderer.act(async () => {
      input.props.onChange({ target: { value: "How much is the deposit?" } });
    });
    const form = renderer.root.findByType("form");
    // First try fails; the retry reuses the same client_request_id.
    await TestRenderer.act(async () => { await form.props.onSubmit({ preventDefault() {} }); });
    assert.match(JSON.stringify(renderer.toJSON()), /temporary failure/);
    await TestRenderer.act(async () => { await form.props.onSubmit({ preventDefault() {} }); });
    assert.equal(askCalls.length, 2);
    assert.equal(askCalls[0][1].client_request_id, askCalls[1][1].client_request_id);
    assert.deepEqual(askCalls[1][1].document_version_ids, ["v1"]);
    assert.equal(askCalls[1][1].question, "How much is the deposit?");

    tree = JSON.stringify(renderer.toJSON());
    assert.match(tree, /The deposit is 500,000 naira\./);
    assert.match(tree, /a deposit of 500,000 naira/);
    assert.match(tree, /wasn't found in the document/);
    assert.match(tree, /not what the law says/);

    // Saving the documents for a law check is separate and optional.
    const save = renderer.root.findAllByType("button").find((b) => btnText(b).includes("law check"));
    await TestRenderer.act(async () => { await save.props.onClick(); });
    assert.deepEqual(scopeCalls[0][1].document_version_ids, ["v1"]);
    assert.equal(scopeCalls[0][1].contract_set_version_id, "cs_1");
  } finally {
    await TestRenderer.act(async () => renderer.unmount());
  }
});
