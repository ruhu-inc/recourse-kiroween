import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const { ScreeningStep } = loadSource("../src/components/ScreeningStep.tsx", (id) => {
  if (id === "../lib/api") return { api: {} };
  return require(id);
});
const { ScreeningInbox } = loadSource("../src/components/ScreeningInbox.tsx", (id) => {
  if (id === "../lib/api") return { api: {} };
  return require(id);
});

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (typeof node === "object" && node.children) return textOf(node.children);
  return "";
}

function buttonByLabel(root, label) {
  return root.findAllByType("button").find((b) =>
    b.children.filter((c) => typeof c === "string").join("").includes(label),
  );
}

test("ScreeningStep: client preview, approve with client_request_id, neutral unavailable, withdraw, and no party-name leaks", async () => {
  const consoleCalls = [];
  const origLog = console.log;
  const origWarn = console.warn;
  const origErr = console.error;
  console.log = (...a) => consoleCalls.push(a.join(" "));
  console.warn = (...a) => consoleCalls.push(a.join(" "));
  console.error = (...a) => consoleCalls.push(a.join(" "));

  const previewCalls = [];
  const createCalls = [];
  const withdrawCalls = [];

  const mockApi = {
    async previewConflictScreening(matterId, body) {
      previewCalls.push({ matterId, body });
      return {
        recipient: { agent_id: body.recipient_agent_id, display_name: "Test Chambers",
                     accountable_principal: "Test Chambers", agent_type: "professional" },
        shared: { purpose: "housing", consent_scope: "conflict_screening_only", parties: body.parties },
        package_hash: "a".repeat(64),
        excluded: ["narrative", "documents", "facts", "contract text"],
        note: "Shared only so the recipient can check for conflicts.",
      };
    },
    async createConflictScreening(matterId, body) {
      createCalls.push({ matterId, body });
      return {
        id: "scr_100",
        recipient_agent_id: body.recipient_agent_id,
        status: "requested",
        revision: 1,
        expires_at: "2026-12-01T00:00:00Z",
        package_hash: body.package_hash,
      };
    },
    async withdrawScreening(screeningId, operationId) {
      withdrawCalls.push({ screeningId, operationId });
      return {
        id: screeningId,
        recipient_agent_id: "ag_1",
        status: "withdrawn",
        revision: 2,
        expires_at: null,
        package_hash: "a".repeat(64),
      };
    },
    async previewSubstantiveConsent() {
      throw new Error("not used here");
    },
    async createSubstantiveConsent() {
      throw new Error("not used here");
    },
    async revokeSubstantiveConsent() {
      throw new Error("not used here");
    },
  };

  try {
    let renderer;
    await act(async () => {
      renderer = TestRenderer.create(
        React.createElement(ScreeningStep, {
          matterId: "m_1",
          recipientAgentId: "ag_1",
          recipientDisplayName: "Harbour Law",
          client: mockApi,
        }),
      );
    });

    const initialText = textOf(renderer.toJSON());
    assert.match(initialText, /doesn't make them your lawyer/i);
    assert.doesNotMatch(initialText, /Access needs fresh screening or consent/i);

    const inputs = renderer.root.findAllByType("input");
    await act(async () => {
      inputs[0].props.onChange({ target: { value: "Jane Secret Client" } });
      inputs[1].props.onChange({ target: { value: "Acme Landlord Ltd" } });
    });

    await act(async () => {
      await buttonByLabel(renderer.root, "Preview screening package").props.onClick();
    });
    assert.equal(previewCalls.length, 1);
    assert.equal(previewCalls[0].body.parties.length, 2);
    // The hash is kept for audit but folded under Technical details; the visible
    // text says in plain words that this exact package is what the firm receives.
    const preview = renderer.root.findByProps({ className: "screening-preview" });
    assert.match(textOf(preview.findByType("details")), /Package hash/);
    const visible = preview.children
      .filter((child) => typeof child === "object" && child.type !== "details")
      .map((child) => textOf(child))
      .join(" ");
    assert.doesNotMatch(visible, /a{64}/);
    assert.match(textOf(preview), /This exact package is what the firm receives/);

    await act(async () => {
      await buttonByLabel(renderer.root, "Approve screening package").props.onClick();
    });
    assert.equal(createCalls.length, 1);
    assert.ok(createCalls[0].body.client_request_id.startsWith("scr-"));
    assert.equal(createCalls[0].body.package_hash, "a".repeat(64));

    await act(async () => {
      await buttonByLabel(renderer.root, "Withdraw Check").props.onClick();
    });
    assert.equal(withdrawCalls.length, 1);
    assert.equal(withdrawCalls[0].screeningId, "scr_100");
    assert.ok(withdrawCalls[0].operationId.startsWith("wd-"));

    // Neutral unavailable rendering.
    await act(async () => {
      renderer = TestRenderer.create(
        React.createElement(ScreeningStep, {
          matterId: "m_1",
          recipientAgentId: "ag_1",
          recipientDisplayName: "Harbour Law",
          initialScreening: {
            id: "scr_101",
            recipient_agent_id: "ag_1",
            status: "unavailable",
            revision: 2,
            expires_at: null,
            package_hash: "b".repeat(64),
          },
          client: mockApi,
        }),
      );
    });
    const unavailText = textOf(renderer.toJSON());
    assert.match(unavailText, /Unavailable/);
    assert.match(unavailText, /No further details are disclosed/i);

    // No party name logged to console.
    const allConsole = consoleCalls.join("\n");
    assert.doesNotMatch(allConsole, /Jane Secret Client/);
    assert.doesNotMatch(allConsole, /Acme Landlord Ltd/);
  } finally {
    console.log = origLog;
    console.warn = origWarn;
    console.error = origErr;
  }
});

test("ScreeningInbox: inbox hides party names and decision sends expected_revision and operation_id", async () => {
  const decisionCalls = [];
  const mockInboxApi = {
    async listConflictScreeningInbox() {
      return { screenings: [] };
    },
    async getScreening(screeningId) {
      return {
        id: screeningId,
        role: "screener",
        recipient_agent_id: "ag_1",
        state: "requested",
        effective_state: "requested",
        revision: 3,
        package: {
          purpose: "housing",
          parties: [["counterparty", "Confidential Party Name"]],
        },
        package_hash: "c".repeat(64),
        expires_at: "2026-12-01T00:00:00Z",
        reason_code: null,
      };
    },
    async recordScreeningDecision(screeningId, body) {
      decisionCalls.push({ screeningId, body });
      return {
        id: screeningId,
        state: "cleared",
        revision: body.expected_revision + 1,
        expires_at: "2026-12-31T00:00:00Z",
      };
    },
  };

  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(
      React.createElement(ScreeningInbox, {
        initialItems: [
          {
            id: "scr_200",
            recipient_agent_id: "ag_1",
            state: "requested",
            revision: 3,
            party_count: 2,
            requested_at: "2026-11-19T00:00:00Z",
            expires_at: "2026-12-01T00:00:00Z",
          },
        ],
        client: mockInboxApi,
      }),
    );
  });

  // Before opening, inbox shows counts only and zero party names.
  const inboxText = textOf(renderer.toJSON());
  assert.match(inboxText, /2 parties/);
  assert.doesNotMatch(inboxText, /Confidential Party Name/);

  await act(async () => {
    await buttonByLabel(renderer.root, "Open package").props.onClick();
  });
  const detailText = textOf(renderer.toJSON());
  assert.match(detailText, /Revision:?\s*3/);
  assert.match(detailText, /Confidential Party Name/);

  await act(async () => {
    await buttonByLabel(renderer.root, "Record decision").props.onClick();
  });
  assert.equal(decisionCalls.length, 1);
  assert.equal(decisionCalls[0].screeningId, "scr_200");
  assert.equal(decisionCalls[0].body.expected_revision, 3);
  assert.ok(decisionCalls[0].body.operation_id.startsWith("dec-"));
  // A new request can only be taken into review first (K16).
  assert.equal(decisionCalls[0].body.decision, "start_review");
  assert.equal(decisionCalls[0].body.reason_code, null);
});

test("Task 3.4: stale conflict screening gating text is removed from api.ts and fixtures.ts", () => {
  const apiSrc = fs.readFileSync(path.resolve("../packages/core/src/api.ts"), "utf8");
  const fixturesSrc = fs.readFileSync(path.resolve("src/preview/fixtures.ts"), "utf8");
  assert.doesNotMatch(apiSrc, /task 8\.10/);
  assert.doesNotMatch(fixturesSrc, /until conflict screening is built/i);
});
