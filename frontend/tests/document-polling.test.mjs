import assert from "node:assert/strict";
import test from "node:test";
import { loadSource } from "./load-source.mjs";

const { documentsSettling, NEW_UPLOAD_SCAN_WAIT_MS } = loadSource("../src/lib/documentPolling.ts");

const now = Date.parse("2026-11-26T12:00:00Z");
const ago = (ms) => new Date(now - ms).toISOString();
const doc = (...versions) => ({ id: "d", matter_id: "m", state: "x", revision: 0, current_version_id: null,
  versions: versions.map((v, i) => ({ id: `v${i}`, state_reason: null, detected_type: null, size_bytes: 1,
    page_count: null, uploaded_at: null, superseded: false, model_eligible: false, extraction: null, ...v })) });

test("a document being scanned or read is checked again", () => {
  for (const state of ["uploading", "scanning", "extracting"]) {
    assert.equal(documentsSettling([doc({ state })], now), true, state);
  }
});

test("a file just uploaded and waiting for its scan is checked again until the scanner picks it up", () => {
  // On 2026-11-26 a .docx stayed on "Waiting for a safety scan" in production
  // until the page was reloaded, though the worker had read it within a second.
  assert.equal(documentsSettling([doc({ state: "quarantined", uploaded_at: ago(2000) })], now), true);
});

test("a file still waiting for its scan after a few minutes is not polled for ever", () => {
  assert.equal(documentsSettling([doc({ state: "quarantined", uploaded_at: ago(NEW_UPLOAD_SCAN_WAIT_MS + 1) })], now), false);
  assert.equal(documentsSettling([doc({ state: "quarantined", uploaded_at: null })], now), false);
});

test("settled or superseded versions are not polled", () => {
  assert.equal(documentsSettling([doc({ state: "ready" }, { state: "rejected" })], now), false);
  assert.equal(documentsSettling([doc({ state: "scanning", superseded: true })], now), false);
  assert.equal(documentsSettling([], now), false);
});
