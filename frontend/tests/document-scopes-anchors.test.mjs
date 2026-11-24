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

test("ReviewScopePicker creates scope, reuses client_request_id on retry, and starts research", async () => {
  const scopeCalls = [];
  const researchCalls = [];
  let attempt = 0;

  const { ReviewScopePicker } = loadReviewScopePicker({
    createReviewScope: async (matterId, body) => {
      attempt++;
      scopeCalls.push([matterId, body]);
      if (attempt === 1) throw new Error("temporary failure");
      return {
        review_scope: {
          id: "scope_99",
          matter_id: matterId,
          state: "active",
          revision: 1,
          document_version_ids: body.document_version_ids,
          reading_version_ids: body.reading_version_ids,
          contract_set_version_id: body.contract_set_version_id,
          objective: body.objective,
          missing_schedules: ["Schedule C"],
          created_at: "2026-11-19T00:00:00Z",
        },
      };
    },
    startResearch: async (matterId, body) => {
      researchCalls.push([matterId, body]);
      return { plan_id: "plan_1", job_id: "job_1", state: "queued" };
    },
  });

  const btnText = (b) => b.children.filter((c) => typeof c === "string").join("");
  let renderer;
  await TestRenderer.act(async () => {
    renderer = TestRenderer.create(
      React.createElement(ReviewScopePicker, {
        matterId: "m1",
        documents: [makeDoc("d1", "v1"), makeDoc("d2", "v2", { model_eligible: false, state: "quarantined" })],
        availableReadingIds: ["rd_1"],
        readingLabels: { rd_1: "Lease.pdf · As authored" },
        availableContractSetId: "cs_1",
      }),
    );
  });
  try {
    // Readings are named by document and view, never by a truncated ID.
    const initialTree = JSON.stringify(renderer.toJSON());
    assert.match(initialTree, /Lease\.pdf · As authored/);
    assert.doesNotMatch(initialTree, /Reading rd_1/);

    const createBtn = renderer.root
      .findAllByType("button")
      .find((b) => btnText(b).includes("Create review scope"));
    assert.ok(createBtn);

    // First click fails; second click retries with the exact same client_request_id.
    await TestRenderer.act(async () => {
      await createBtn.props.onClick();
    });
    assert.match(JSON.stringify(renderer.toJSON()), /temporary failure/);

    await TestRenderer.act(async () => {
      await createBtn.props.onClick();
    });
    assert.equal(scopeCalls.length, 2);
    assert.equal(scopeCalls[0][1].client_request_id, scopeCalls[1][1].client_request_id);
    assert.deepEqual(scopeCalls[1][1].document_version_ids, ["v1"]);
    assert.deepEqual(scopeCalls[1][1].reading_version_ids, ["rd_1"]);
    assert.equal(scopeCalls[1][1].contract_set_version_id, "cs_1");

    const tree = JSON.stringify(renderer.toJSON());
    assert.match(tree, /Review scope ready/);
    assert.match(tree, /Schedule C/);

    // Enter question and start research with the created scope id.
    const inputs = renderer.root.findAllByType("input");
    const questionInput = inputs[inputs.length - 1];
    await TestRenderer.act(async () => {
      questionInput.props.onChange({ target: { value: "Is the termination clause valid?" } });
    });
    const researchBtn = renderer.root
      .findAllByType("button")
      .find((b) => btnText(b).includes("Start research on these documents"));
    assert.ok(researchBtn);
    await TestRenderer.act(async () => {
      await researchBtn.props.onClick();
    });
    assert.equal(researchCalls.length, 1);
    assert.equal(researchCalls[0][0], "m1");
    assert.equal(researchCalls[0][1].review_scope_id, "scope_99");
    assert.equal(researchCalls[0][1].question, "Is the termination clause valid?");
  } finally {
    await TestRenderer.act(async () => renderer.unmount());
  }
});
