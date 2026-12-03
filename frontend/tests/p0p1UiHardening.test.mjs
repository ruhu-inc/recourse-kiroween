import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);

class FakeApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (typeof node === "object" && node.children) return textOf(node.children);
  return "";
}

function findButton(root, label) {
  return root.findAllByType("button").find((b) => textOf(b).includes(label));
}

// ============================================================================
// P0.5 — Notification status labels & click navigation
// ============================================================================

test("P0.5: SAFE_NOTIFICATION_STATUS covers all backend/referral/billing codes and routes consultation/referral/billing", () => {
  const {
    SAFE_NOTIFICATION_STATUS,
    safeStatusText,
    resolveNavigationTarget,
  } = loadSource("../src/lib/notifications.ts", (id) => require(id));

  const requiredCodes = [
    "held_request_waiting",
    "held_request_released",
    "held_request_expired",
    "consultation_delivered",
    "consultation_decided",
    "referral_pending_client",
    "referral_awaiting_lawyer",
    "referral_accepted",
    "referral_declined",
    "referral_withdrawn",
    "quote_sent",
    "quote_accepted",
    "quote_declined",
    "invoice_issued",
    "invoice_paid",
    "invoice_disputed",
    "screening_decided",
    "consent_needed",
  ];

  for (const code of requiredCodes) {
    assert.ok(
      Object.prototype.hasOwnProperty.call(SAFE_NOTIFICATION_STATUS, code),
      `missing status code: ${code}`,
    );
    const label = safeStatusText(code);
    assert.notEqual(label, "State update available", `unexpected fallback for ${code}`);
    assert.ok(label.length > 0);
  }

  assert.deepEqual(
    resolveNavigationTarget({
      objectType: "consultation",
      objectId: "c1",
      matterId: null,
      taskId: null,
    }),
    { kind: "practice", tab: "inbox" },
  );

  assert.deepEqual(
    resolveNavigationTarget({
      objectType: "referral",
      objectId: "ref1",
      matterId: null,
      taskId: null,
    }),
    { kind: "practice", tab: "referrals" },
  );

  assert.deepEqual(
    resolveNavigationTarget({
      objectType: "billing",
      objectId: "inv1",
      matterId: null,
      taskId: null,
    }),
    { kind: "practice", tab: "billing" },
  );

  assert.deepEqual(
    resolveNavigationTarget({
      objectType: "billing",
      objectId: "inv1",
      matterId: "mat_77",
      taskId: null,
    }),
    { kind: "matter", matterId: "mat_77", taskId: null, tab: "billing" },
  );
});

// ============================================================================
// P1.4 — documentsExtendedApi routes, MatterDocuments, and SharedDocReader
// ============================================================================

test("P1.4: documentsExtendedApi calls exact backend endpoints and refuses unauthenticated replaceDocument", async () => {
  const reqCalls = [];
  const extApi = loadSource("../src/lib/documentsExtendedApi.ts", (id) => {
    if (id === "./api") {
      return {
        ApiError: FakeApiError,
        apiUrl: (path) => path,
        sessionToken: async () => { throw new Error("Not signed in: no session token available."); },
        req: async (method, path, body) => {
          reqCalls.push({ method, path, body });
          return { ok: true };
        },
      };
    }
    return require(id);
  });

  await extApi.deleteDocument("m-1", "doc-1");
  await extApi.listReadings("m-1", "doc-1");
  await extApi.createReading("m-1", "doc-1", {
    client_request_id: "rd-1",
    view: "as_authored",
    expected_extraction_hash: "a".repeat(64),
    expected_revision_map_hash: "b".repeat(64),
  });
  await extApi.confirmReading("m-1", "doc-1", "r-1", 1);
  await extApi.listContractSets("m-1");
  await extApi.createContractSet("m-1", {
    client_request_id: "cs-1",
    members: [{ reading_version_id: "r-1", role: "main", label: null }],
  });
  await extApi.confirmContractSet("m-1", "cs-1", 1);
  await extApi.readRecipientSharedDocument("ag-9", {
    matter_id: "m-1",
    purpose: "document_review",
    package_hash: "c".repeat(64),
    package_revision: 1,
    version_id: "ver-1",
  });
  await extApi.listHeldRequests("m-1");
  await extApi.withdrawHeldRequest("hr-1");
  await extApi.listMandates("m-1");
  await extApi.revokeMandate("man-1");
  await extApi.getDelegationPolicy("cfg-1");
  await extApi.saveDelegationPolicy("cfg-1", {
    expected_revision: 0,
    operation_id: "op-1",
    workflow: { name: "wf" },
    policy: { default_mode: "prohibited" },
  });

  assert.deepEqual(
    reqCalls.map((c) => `${c.method} ${c.path}`),
    [
      "DELETE /v1/matters/m-1/documents/doc-1",
      "GET /v1/matters/m-1/documents/doc-1/readings",
      "POST /v1/matters/m-1/documents/doc-1/readings",
      "POST /v1/matters/m-1/documents/doc-1/readings/r-1/confirm",
      "GET /v1/matters/m-1/contract-sets",
      "POST /v1/matters/m-1/contract-sets",
      "POST /v1/matters/m-1/contract-sets/cs-1/confirm",
      "POST /v1/recipients/ag-9/shared-documents/read",
      "GET /v1/inquiries/m-1/held-requests",
      "POST /v1/held-requests/hr-1/withdraw",
      "GET /v1/inquiries/m-1/mandates",
      "POST /v1/mandates/man-1/revoke",
      "GET /v1/agents/configs/cfg-1/delegation",
      "POST /v1/agents/configs/cfg-1/delegation",
    ],
  );

  // replaceDocument must fail closed without a token and send Bearer token when available.
  const blob = new Blob(["%PDF-1.4"], { type: "application/pdf" });
  await assert.rejects(
    extApi.replaceDocument("m-1", "doc-1", blob),
    /no session token available/i,
  );

  const origFetch = globalThis.fetch;
  const fetchCalls = [];
  globalThis.fetch = async (url, init) => {
    fetchCalls.push({ url, init });
    return {
      ok: true,
      json: async () => ({ document: { id: "doc-1" }, deduplicated: false }),
    };
  };
  try {
    const replaced = await extApi.replaceDocument("m-1", "doc-1", blob, {
      getToken: async () => "firebase-jwt-token",
    });
    assert.equal(replaced.deduplicated, false);
    assert.equal(fetchCalls.length, 1);
    assert.equal(fetchCalls[0].url, "/v1/matters/m-1/documents/doc-1/replace");
    assert.equal(fetchCalls[0].init.method, "POST");
    assert.equal(fetchCalls[0].init.headers.Authorization, "Bearer firebase-jwt-token");
    assert.equal(fetchCalls[0].init.headers["Content-Type"], "application/pdf");
  } finally {
    globalThis.fetch = origFetch;
  }
});

test("P1.4: MatterDocuments relies on clean uploads as they are, asks once for a file with tracked changes, groups documents, replaces and deletes", async () => {
  const scopePickerProps = [];
  const docNamesMod = loadSource("../src/lib/documentNames.ts", (id) => require(id));
  const { MatterDocuments } = loadSource("../src/components/MatterDocuments.tsx", (id) => {
    if (id === "../lib/api") {
      return {
        ACCEPTED_DOCUMENT_TYPES: ".pdf,.docx",
        api: {
          documentFacts: async () => ({ facts: [] }),
          decideDocumentFact: async () => ({}),
        },
      };
    }
    if (id === "../lib/documentNames") return docNamesMod;
    if (id === "./AnchorViewer") return { AnchorViewer: () => null };
    if (id === "./ReviewScopePicker") {
      return {
        ReviewScopePicker: (props) => {
          scopePickerProps.push(props);
          return React.createElement("div", {
            "data-testid": "review-scope-picker-stub",
            "data-contract-set-id": props.availableContractSetId ?? "",
          });
        },
      };
    }
    return require(id);
  });

  const reading = (id, docId, view, state) => ({
    id, document_id: docId, document_version_id: `ver-${docId}`, extraction_version_id: "ext-1",
    view, state, state_reason: state === "confirmed" ? "as_uploaded" : null, revision: state === "confirmed" ? 2 : 1,
    document_sha256: "a".repeat(64), extraction_hash: "e".repeat(64), revision_map_hash: "r".repeat(64),
    reading_hash: "h".repeat(64), selected_revision_ids: [], detected_features: [], omitted_features: [],
    unsupported_features: [], revision_metadata: [], alternative_anchor_ids: [], confirmed: state === "confirmed",
    confirmed_by_user_id: null, confirmed_at: null, supersedes_id: null,
  });
  // doc-1 has tracked changes (one way to read it); doc-2 is a clean upload,
  // already relied on as uploaded.
  const readings = { "doc-1": [], "doc-2": [reading("rd-2", "doc-2", "as_authored", "confirmed")] };
  let contractSetsList = [];
  const calls = [];
  let changedCount = 0;

  const mockExtendedClient = {
    async listReadings(_matterId, docId) {
      const tracked = docId === "doc-1";
      return {
        document_id: docId,
        document_version_id: `ver-${docId}`,
        ready_for_selection: true,
        blocked_reason: null,
        views: [
          { view: "as_authored", available: !tracked, reason: tracked ? "view_not_renderable" : null,
            requires_revision_selection: false, selectable_revision_ids: [] },
          { view: "proposed_changes_applied", available: tracked, reason: tracked ? null : "no_tracked_changes",
            requires_revision_selection: tracked, selectable_revision_ids: tracked ? ["1"] : [] },
        ],
        revisions: [],
        extraction_version_id: "ext-1",
        document_sha256: "a".repeat(64),
        extraction_hash: "e".repeat(64),
        revision_map_hash: "r".repeat(64),
        detected_features: tracked ? ["tracked_changes"] : [],
        omitted_features: [],
        unsupported_features: [],
        warnings: [],
        readings: readings[docId],
      };
    },
    async createReading(matterId, docId, body) {
      calls.push({ kind: "createReading", matterId, docId, body });
      const created = reading("rd-101", docId, body.view, "unconfirmed");
      readings[docId] = [created];
      return created;
    },
    async confirmReading(matterId, docId, readingId, expectedRevision) {
      calls.push({ kind: "confirmReading", matterId, docId, readingId, expectedRevision });
      readings[docId] = readings[docId].map((r) => (r.id === readingId ? { ...r, state: "confirmed", confirmed: true, revision: r.revision + 1 } : r));
      return readings[docId][0];
    },
    async listContractSets() {
      return { contract_sets: contractSetsList };
    },
    async createContractSet(matterId, body) {
      calls.push({ kind: "createContractSet", matterId, body });
      const created = {
        id: "cs-201", matter_id: matterId, state: "unconfirmed", state_reason: null, revision: 1,
        set_hash: "s".repeat(64),
        members: body.members.map((m) => ({ reading_version_id: m.reading_version_id, role: m.role, label: m.label ?? null, reading_hash: "h".repeat(64) })),
        assertions: [], gaps: [], unresolved_conflicts: [], confirmed: false, confirmed_by_user_id: null,
        confirmed_at: null, supersedes_id: null, ready_for_advice: false,
      };
      contractSetsList = [created];
      return created;
    },
    async confirmContractSet(matterId, setId, expectedRevision) {
      calls.push({ kind: "confirmContractSet", matterId, setId, expectedRevision });
      contractSetsList = contractSetsList.map((cs) =>
        cs.id === setId ? { ...cs, state: "confirmed", confirmed: true, ready_for_advice: true, revision: cs.revision + 1 } : cs);
      return contractSetsList[0];
    },
    async replaceDocument(matterId, docId, file) {
      calls.push({ kind: "replaceDocument", matterId, docId, fileType: file.type });
      return { document: { id: docId }, deduplicated: false };
    },
    async deleteDocument(matterId, docId) {
      calls.push({ kind: "deleteDocument", matterId, docId });
    },
  };

  const makeDoc = (id, state) => ({
    id, matter_id: "m-1", state: "active", revision: 1, current_version_id: `ver-${id}`,
    versions: [{
      id: `ver-${id}`, state, state_reason: null, detected_type: "application/pdf", size_bytes: 12000,
      page_count: 3, uploaded_at: "2026-11-20T10:00:00Z", superseded: false,
      model_eligible: state === "ready",
      extraction: { status: "complete", whole_document_coverage: true, missing_pages: null },
    }],
  });

  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(
      React.createElement(MatterDocuments, {
        matterId: "m-1",
        documents: [makeDoc("doc-1", "needs_confirmation"), makeDoc("doc-2", "ready")],
        uploads: [],
        onChanged: () => {
          changedCount += 1;
        },
        extendedClient: mockExtendedClient,
      }),
    );
  });

  try {
    let text = textOf(renderer.toJSON());
    // A clean upload asks nothing about versions, and no "version 2" after one upload.
    assert.doesNotMatch(text, /Choose version to rely on|version 2/i);
    assert.match(text, /tracked changes or comments/);
    assert.match(text, /with the proposed changes applied/);

    // 1. One click records and confirms how to read the tracked-changes file.
    await act(async () => {
      await findButton(renderer.root, "Read It This Way").props.onClick();
    });
    const created = calls.find((c) => c.kind === "createReading");
    assert.equal(created.docId, "doc-1");
    assert.equal(created.body.view, "proposed_changes_applied");
    assert.deepEqual(created.body.selected_revision_ids, ["1"]);
    assert.equal(
      calls.some((c) => c.kind === "confirmReading" && c.readingId === "rd-101" && c.expectedRevision === 1),
      true,
    );

    // 2. With two documents relied on, they can be grouped into one contract.
    await act(async () => {
      findButton(renderer.root, "Group documents").props.onClick();
    });
    await act(async () => {
      await findButton(renderer.root, "Create group").props.onClick();
    });
    const group = calls.find((c) => c.kind === "createContractSet");
    assert.deepEqual(group.body.members.map((m) => m.reading_version_id).sort(), ["rd-101", "rd-2"]);
    assert.equal(group.body.members.filter((m) => m.role === "main").length, 1);
    await act(async () => {
      await findButton(renderer.root, "Confirm group").props.onClick();
    });
    assert.equal(
      calls.some((c) => c.kind === "confirmContractSet" && c.setId === "cs-201" && c.expectedRevision === 1),
      true,
    );
    text = textOf(renderer.toJSON());
    assert.match(text, /Group 1/);
    assert.doesNotMatch(text, /version 2/i);

    // The picker gets the confirmed group.
    const pickerStub = renderer.root.findByProps({ "data-testid": "review-scope-picker-stub" });
    assert.equal(pickerStub.props["data-contract-set-id"], "cs-201");
    assert.ok(scopePickerProps.length > 0);

    // 3. Replace document file upload.
    const fileInput = renderer.root
      .findAllByType("input")
      .find((i) => i.props.type === "file");
    assert.ok(fileInput);
    const replacementFile = new Blob(["new-bytes"], { type: "application/pdf" });
    await act(async () => {
      await fileInput.props.onChange({ target: { files: [replacementFile], value: "x.pdf" } });
    });
    assert.equal(
      calls.some((c) => c.kind === "replaceDocument" && c.docId === "doc-1" && c.fileType === "application/pdf"),
      true,
    );

    // 4. Delete document requires explicit confirmation.
    await act(async () => {
      findButton(renderer.root, "Delete").props.onClick();
    });
    assert.equal(calls.some((c) => c.kind === "deleteDocument"), false);
    await act(async () => {
      await findButton(renderer.root, "Confirm delete").props.onClick();
    });
    assert.equal(calls.some((c) => c.kind === "deleteDocument" && c.docId === "doc-1"), true);
    assert.ok(changedCount >= 4);
  } finally {
    await act(async () => renderer.unmount());
  }
});

test("P1.4: SharedDocReader calls guarded recipient read endpoint for file and excerpt and handles 409 closure", async () => {
  const { SharedDocReader } = loadSource("../src/components/SharedDocReader.tsx", (id) => {
    if (id === "../lib/documentsExtendedApi") {
      return { ApiError: FakeApiError, documentsExtendedApi: {} };
    }
    return require(id);
  });

  const calls = [];
  let mode = "file";
  const mockClient = {
    async readRecipientSharedDocument(recipientAgentId, body) {
      calls.push({ recipientAgentId, body });
      if (mode === "denied") {
        throw new FakeApiError(409, "Substantive access gate is closed for this file or excerpt.");
      }
      if (body.anchor_id) {
        return {
          kind: "excerpt",
          anchor_id: body.anchor_id,
          version_id: "ver-9",
          block_kind: "paragraph",
          block_ref: "p2",
          page: 2,
          printed_page_label: "2",
          quote: "Notice period is 30 days.",
          quote_hash: "q".repeat(64),
          screening_id: "scr-1",
          screening_revision: 2,
          consent_id: "con-1",
          consent_revision: 1,
        };
      }
      return {
        kind: "file",
        version_id: body.version_id,
        document_id: "doc-9",
        sha256: "f".repeat(64),
        detected_type: "application/pdf",
        page_count: 4,
        status: "complete",
        text_content: "Full consented contract text.",
        warnings: [],
        screening_id: "scr-1",
        screening_revision: 2,
        consent_id: "con-1",
        consent_revision: 1,
      };
    },
  };

  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(
      React.createElement(SharedDocReader, {
        recipientAgentId: "ag-prof-1",
        initialMatterId: "mat-1",
        initialPurpose: "document_review",
        initialPackageHash: "a".repeat(64),
        initialPackageRevision: 2,
        initialVersionId: "ver-9",
        client: mockClient,
      }),
    );
  });

  try {
    const form = renderer.root.findByType("form");
    await act(async () => {
      await form.props.onSubmit({ preventDefault() {} });
    });
    assert.equal(calls.length, 1);
    assert.equal(calls[0].recipientAgentId, "ag-prof-1");
    assert.equal(calls[0].body.version_id, "ver-9");
    assert.equal(calls[0].body.anchor_id, null);
    assert.match(textOf(renderer.toJSON()), /Full consented contract text\./);

    // Switch to excerpt mode and read an excerpt.
    await act(async () => {
      findButton(renderer.root, "Consented excerpt").props.onClick();
    });
    const anchorInput = renderer.root.findByProps({ "aria-label": "Excerpt anchor ID" });
    await act(async () => {
      anchorInput.props.onChange({ target: { value: "anc-55" } });
    });
    await act(async () => {
      await renderer.root.findByType("form").props.onSubmit({ preventDefault() {} });
    });
    assert.equal(calls[1].body.version_id, null);
    assert.equal(calls[1].body.anchor_id, "anc-55");
    assert.match(textOf(renderer.toJSON()), /Notice period is 30 days\./);

    // Simulate 409 gate closed error.
    mode = "denied";
    await act(async () => {
      await renderer.root.findByType("form").props.onSubmit({ preventDefault() {} });
    });
    assert.match(textOf(renderer.toJSON()), /Substantive access gate is closed/i);
  } finally {
    await act(async () => renderer.unmount());
  }
});

// ============================================================================
// P1.5 — Full ScreeningInbox auto-load & Disclosures re-export
// ============================================================================

test("P1.5: Disclosures re-exports full ScreeningInbox with auto-load on mount/version and needs_information + custom clearance fields", async () => {
  const screeningInboxMod = loadSource("../src/components/ScreeningInbox.tsx", (id) => {
    if (id === "../lib/api") return { api: {} };
    return require(id);
  });
  const disclosuresMod = loadSource("../src/components/Disclosures.tsx", (id) => {
    if (id === "./ScreeningInbox") return screeningInboxMod;
    if (id === "../lib/api") return { ApiError: FakeApiError, api: {} };
    if (id === "../lib/documentsExtendedApi") return { documentsExtendedApi: {} };
    return require(id);
  });

  assert.equal(disclosuresMod.ScreeningInbox, screeningInboxMod.ScreeningInbox);

  let loadCalls = 0;
  const decisions = [];
  const mockClient = {
    async listConflictScreeningInbox() {
      loadCalls += 1;
      return {
        screenings: [
          {
            id: "scr-auto-1",
            recipient_agent_id: "ag-1",
            state: "requested",
            revision: 1,
            party_count: 2,
            requested_at: "2026-11-21T08:00:00Z",
            expires_at: "2026-12-21T08:00:00Z",
          },
        ],
      };
    },
    async getScreening(id) {
      return {
        id,
        role: "screener",
        recipient_agent_id: "ag-1",
        state: "in_review",
        effective_state: "in_review",
        revision: 1,
        package: {
          purpose: "housing",
          parties: [["client", "Jordan Client"]],
        },
        package_hash: "a".repeat(64),
        expires_at: "2026-12-21T08:00:00Z",
        reason_code: null,
      };
    },
    async recordScreeningDecision(id, body) {
      decisions.push({ id, body });
      return {
        id,
        state: body.decision === "clear" ? "cleared" : body.decision,
        revision: body.expected_revision + 1,
        expires_at: "2026-12-21T08:00:00Z",
      };
    },
  };

  const FullScreeningInbox = disclosuresMod.ScreeningInbox;
  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(
      React.createElement(FullScreeningInbox, { version: 0, client: mockClient }),
    );
  });

  try {
    assert.equal(loadCalls, 1);
    assert.match(textOf(renderer.toJSON()), /scr-auto-1/);

    // Updating version triggers auto-refresh.
    await act(async () => {
      renderer.update(
        React.createElement(FullScreeningInbox, { version: 1, client: mockClient }),
      );
    });
    assert.equal(loadCalls, 2);

    // Open screening and verify custom valid_days, permitted_purpose, files_allowed, and needs_information.
    await act(async () => {
      await findButton(renderer.root, "Open package").props.onClick();
    });

    const decisionSelect = renderer.root.findByProps({ "aria-label": "Screening decision" });
    await act(async () => {
      decisionSelect.props.onChange({ target: { value: "needs_information" } });
    });
    await act(async () => {
      await findButton(renderer.root, "Record decision").props.onClick();
    });
    assert.equal(decisions[0].body.decision, "needs_information");
    assert.equal(decisions[0].body.reason_code, "need_party_identifiers");

    // Switch to clear with custom valid_days, permitted_purpose, and files_allowed=true.
    await act(async () => {
      decisionSelect.props.onChange({ target: { value: "clear" } });
    });
    await act(async () => {
      renderer.root.findByProps({ "aria-label": "Valid days" }).props.onChange({ target: { value: "45" } });
      renderer.root
        .findByProps({ "aria-label": "Cleared for" })
        .props.onChange({ target: { value: "document_review" } });
      const filesCheckbox = renderer.root
        .findAllByType("input")
        .find((i) => i.props.type === "checkbox");
      filesCheckbox.props.onChange({ target: { checked: true } });
    });
    await act(async () => {
      await findButton(renderer.root, "Record decision").props.onClick();
    });
    assert.equal(decisions[1].body.decision, "clear");
    assert.equal(decisions[1].body.valid_days, 45);
    assert.equal(decisions[1].body.permitted_purpose, "document_review");
    assert.equal(decisions[1].body.files_allowed, true);
  } finally {
    await act(async () => renderer.unmount());
  }
});

// ============================================================================
// P1.6 — Held Requests withdraw, Mandate revoke, Work Order completion,
//        Billing capabilities banner, and Delegation policy controls
// ============================================================================

test("P1.6: ClientDisclosures lists held requests & mandates, withdraws held request, revokes mandate, and handles 404 gracefully", async () => {
  const { ClientDisclosures } = loadSource("../src/components/Disclosures.tsx", (id) => {
    if (id === "./ScreeningInbox") return { ScreeningInbox: () => null };
    if (id === "../lib/api") {
      return {
        ApiError: FakeApiError,
        api: {
          disclosures: async () => ({ disclosures: [] }),
        },
      };
    }
    if (id === "../lib/documentsExtendedApi") return { documentsExtendedApi: {} };
    return require(id);
  });

  const actions = [];
  let sentCallbacks = 0;
  const mockExtendedClient = {
    async listHeldRequests() {
      return {
        held_requests: [
          {
            id: "hr-42",
            recipient_agent_id: "ag-1",
            recipient_name: "Oak Law Desk",
            purpose: "consultation_request",
            state: "waiting",
            reason: "screening_required",
            revision: 1,
          },
        ],
      };
    },
    async withdrawHeldRequest(id) {
      actions.push(["withdraw", id]);
      return { id, state: "withdrawn", revision: 2 };
    },
    async listMandates() {
      return {
        mandates: [
          {
            id: "man-7",
            goal: "Initial tenancy deposit inquiry",
            state: "active",
            allowed_recipient_agent_ids: ["ag-1"],
            allowed_message_types: ["consultation_request"],
            shareable_fact_keys: ["deposit_amount"],
            max_messages: 3,
          },
        ],
      };
    },
    async revokeMandate(id) {
      actions.push(["revoke", id]);
      return {
        id,
        goal: "Initial tenancy deposit inquiry",
        state: "revoked",
        allowed_recipient_agent_ids: ["ag-1"],
        allowed_message_types: ["consultation_request"],
        shareable_fact_keys: ["deposit_amount"],
        max_messages: 3,
      };
    },
  };

  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(
      React.createElement(ClientDisclosures, {
        matter: "m-1",
        version: 1,
        onSent: async () => {
          sentCallbacks += 1;
        },
        extendedClient: mockExtendedClient,
      }),
    );
  });

  try {
    const initialText = textOf(renderer.toJSON());
    assert.match(initialText, /Held requests/);
    assert.match(initialText, /Oak Law Desk/);
    assert.match(initialText, /Active mandates/);
    assert.match(initialText, /Initial tenancy deposit inquiry/);

    await act(async () => {
      await findButton(renderer.root, "Withdraw").props.onClick();
    });
    assert.deepEqual(actions[0], ["withdraw", "hr-42"]);
    assert.match(textOf(renderer.toJSON()), /withdrawn/i);

    await act(async () => {
      await findButton(renderer.root, "Revoke mandate").props.onClick();
    });
    assert.deepEqual(actions[1], ["revoke", "man-7"]);
    assert.match(textOf(renderer.toJSON()), /revoked/i);
    assert.equal(sentCallbacks, 2);
  } finally {
    await act(async () => renderer.unmount());
  }

  // Verify 404 from held-requests / mandates endpoints is handled gracefully without error alerts.
  let renderer404;
  await act(async () => {
    renderer404 = TestRenderer.create(
      React.createElement(ClientDisclosures, {
        matter: "m-2",
        version: 1,
        onSent: async () => {},
        extendedClient: {
          async listHeldRequests() {
            throw new FakeApiError(404, "Not found");
          },
          async withdrawHeldRequest() {
            throw new Error("unused");
          },
          async listMandates() {
            throw new FakeApiError(404, "Not found");
          },
          async revokeMandate() {
            throw new Error("unused");
          },
        },
      }),
    );
  });
  try {
    const txt = textOf(renderer404.toJSON());
    assert.match(txt, /No active disclosures or pending private requests/i);
    assert.equal(renderer404.root.findAllByProps({ role: "alert" }).length, 0);
  } finally {
    await act(async () => renderer404.unmount());
  }
});

test("P1.6: LegalAgentsPanel completes a work order via POST /v1/legal-work-orders/{id}/complete", async () => {
  const apiCalls = [];
  const deliveredProduct = {
    id: "wp-done-1",
    revision: 1,
    work_order_id: "wo-50",
    work_order_revision: 2,
    product_version: 1,
    owner_principal_id: "org:f1",
    matter_id: "m-1",
    legal_agent_instance_id: "inst-1",
    task_type: "legal_drafting",
    capability_version_id: "cap-v1",
    status: "complete",
    is_private: true,
    ai_prepared: true,
    human_reviewed: false,
    archived_inert: false,
    body: { summary: "Indemnity cap revised to 12 months fees." },
    evidence: [],
    validation_results: {},
    limits: ["UK law only"],
    unresolved_issues: [],
    usage: { tokens_used: 0, cost_usd_nanos: 0 },
    resolved_input_manifest: {},
    manifest_hash: "a".repeat(64),
    content_hash: "b".repeat(64),
    invalidated_at: null,
    invalidation_reason: null,
    has_docx_export: false,
  };

  const workOrder = {
    id: "wo-50",
    revision: 1,
    owner_principal_id: "org:f1",
    instructing_agent_id: "prof-ag-1",
    instructing_user_id: "u-1",
    legal_agent_instance_id: "inst-1",
    legal_agent_id: "ag-1",
    task_type: "legal_drafting",
    task_type_version_id: "ttv-1",
    capability_version_id: "cap-v1",
    idempotency_key: "ik-1",
    matter_id: "m-1",
    instruction: "Draft indemnity cap revision.",
    represented_party: "Acme Ltd",
    jurisdiction: "uk",
    source_scope: "official",
    relevant_dates: {},
    desired_output: "legal_memo",
    input_scope_refs: {},
    resolved_manifest: {},
    policy_config_id: "cfg-1",
    policy_version: 1,
    policy_hash: "c".repeat(64),
    screening_id: "scr-1",
    screening_revision: 1,
    substantive_consent_id: "con-1",
    substantive_consent_revision: 1,
    authority_snapshot: {},
    authority_hash: "d".repeat(64),
    durable_task_id: "t-1",
    parent_task_id: null,
    max_delegation_depth: 0,
    max_clarification_rounds: 3,
    clarification_rounds_used: 0,
    clarifications: [],
    budget_max_tokens: 10000,
    budget_max_cost_usd_nanos: 100_000_000,
    budget_reserved_tokens: 10000,
    budget_reserved_cost_usd_nanos: 100_000_000,
    budget_used_tokens: 0,
    budget_used_cost_usd_nanos: 0,
    deadline_at: null,
    expires_at: null,
    state: "working",
    state_reason: null,
    paused_at: null,
    cancelled_at: null,
    completed_at: null,
    late_results: [],
  };

  const legalAgentsApiMod = loadSource("../src/lib/legalAgentsApi.ts", (id) => {
    if (id === "./api") {
      return {
        ApiError: FakeApiError,
        req: async (method, path, body) => {
          apiCalls.push({ method, path, body });
          if (method === "GET" && path.startsWith("/v1/legal-agents")) return [];
          if (method === "GET" && path.startsWith("/v1/legal-work-orders")) return [workOrder];
          if (method === "POST" && path === "/v1/legal-work-orders/wo-50/complete") {
            return {
              work_order: { ...workOrder, state: "delivered", revision: 2 },
              work_product: deliveredProduct,
              archived_inert: false,
            };
          }
          return {};
        },
        reqRaw: async () => new Response(),
      };
    }
    return require(id);
  });

  const { LegalAgentsPanel } = loadSource("../src/components/LegalAgentsPanel.tsx", (id) => {
    if (id === "../lib/legalAgentsApi") return legalAgentsApiMod;
    if (id === "./LegalAgentsPhasesPanel") return { LegalAgentsPhasesPanel: () => null };
    if (id.endsWith(".css")) return {};
    return require(id);
  });

  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(React.createElement(LegalAgentsPanel, { firmId: "f1" }));
  });

  try {
    await act(async () => {
      findButton(renderer.root, "Record completion").props.onClick();
    });
    const summaryInput = renderer.root.findByProps({ "aria-label": "Work product summary" });
    await act(async () => {
      summaryInput.props.onChange({ target: { value: "Indemnity cap revised to 12 months fees." } });
    });
    const limitsInput = renderer.root.findByProps({ "aria-label": "Completion limitations" });
    await act(async () => {
      limitsInput.props.onChange({ target: { value: "UK law only" } });
    });
    const form = renderer.root.findByProps({ "data-testid": "complete-work-order-form-wo-50" });
    await act(async () => {
      await form.props.onSubmit({ preventDefault() {} });
    });

    const completeCall = apiCalls.find((c) => c.path === "/v1/legal-work-orders/wo-50/complete");
    assert.ok(completeCall);
    assert.equal(completeCall.method, "POST");
    assert.equal(completeCall.body.status, "complete");
    assert.equal(completeCall.body.body.summary, "Indemnity cap revised to 12 months fees.");
    assert.deepEqual(completeCall.body.limits, ["UK law only"]);

    const rendered = textOf(renderer.toJSON());
    assert.match(rendered, /Firm-private work product wp-done-1 recorded/);
    assert.match(rendered, /Indemnity cap revised to 12 months fees\./);
  } finally {
    await act(async () => renderer.unmount());
  }
});

test("P1.6: BillingConsolePanel and ClientBillingPanel fetch GET /v1/billing/capabilities and render honest capability banner", async () => {
  const reqCalls = [];
  const billingApiMod = loadSource("../src/lib/billingApi.ts", (id) => {
    if (id === "./api") {
      return {
        ApiError: FakeApiError,
        req: async (method, path) => {
          reqCalls.push({ method, path });
          return {
            capabilities: {
              "billing.quotes": "available",
              "billing.manual_payments": "available",
              "billing.provider_payments": "disabled",
            },
            live_charging_enabled: false,
            agent_money_actions_allowed: false,
            note: "Manual payment confirmation is available; live provider charging is disabled by default.",
          };
        },
        reqRaw: async () => new Response(),
      };
    }
    return require(id);
  });

  const caps = await billingApiMod.getBillingCapabilities();
  assert.deepEqual(reqCalls, [{ method: "GET", path: "/v1/billing/capabilities" }]);
  assert.equal(
    billingApiMod.formatBillingCapabilitiesBanner(caps),
    "Manual payment confirmation available · Automated provider charging disabled · Agents cannot move money",
  );

  const resolveBillingComponents = (id) => {
    if (id === "../lib/billingApi") return billingApiMod;
    if (id === "../lib/api") return { api: { myProfiles: async () => [] } };
    if (id.endsWith(".css")) return {};
    return require(id);
  };
  const { BillingConsolePanel } = loadSource(
    "../src/components/BillingConsolePanel.tsx",
    resolveBillingComponents,
  );
  const { ClientBillingPanel } = loadSource(
    "../src/components/ClientBillingPanel.tsx",
    resolveBillingComponents,
  );

  let capFetches = 0;
  const mockBillingClient = {
    async getBillingCapabilities() {
      capFetches += 1;
      return caps;
    },
    async getBillingSettings() {
      return {
        agent_id: "ag-1",
        enabled: false,
        payment_step: "manual",
        payment_instructions: "",
        terms_version: "v1",
        default_terms: "",
        default_cancellation_terms: "",
        default_due_days: 14,
        max_payment_reminders: 3,
        revision: 1,
      };
    },
    async listQuotes() {
      return { quotes: [] };
    },
    async listInvoices() {
      return { invoices: [] };
    },
  };

  let consoleRenderer;
  let clientRenderer;
  await act(async () => {
    consoleRenderer = TestRenderer.create(
      React.createElement(BillingConsolePanel, {
        profiles: [],
        client: mockBillingClient,
      }),
    );
    clientRenderer = TestRenderer.create(
      React.createElement(ClientBillingPanel, {
        matterId: "m-1",
        client: mockBillingClient,
      }),
    );
  });

  try {
    assert.equal(capFetches, 2);
    const consoleBanner = textOf(
      consoleRenderer.root.findByProps({ "data-testid": "billing-capabilities-banner" }).children,
    );
    const clientBanner = textOf(
      clientRenderer.root.findByProps({ "data-testid": "billing-capabilities-banner" }).children,
    );
    // The firm sees the payment settings; the client sees what they mean for them.
    assert.match(
      consoleBanner,
      /Manual payment confirmation available · Automated provider charging disabled · Agents cannot move money/,
    );
    assert.match(clientBanner, /You pay the firm directly/);
    assert.match(clientBanner, /No agent can take or move your money/);
    assert.doesNotMatch(clientBanner, /provider charging/);
  } finally {
    await act(async () => consoleRenderer.unmount());
    await act(async () => clientRenderer.unmount());
  }
});

test("P1.6: LiveAgentControls inspects and saves delegation policy for published config ID", async () => {
  const { LiveAgentControls } = loadSource("../src/components/LiveAgentControls.tsx");
  const delegationCalls = [];

  const mockDelegationClient = {
    async getDelegationPolicy(configId) {
      delegationCalls.push(["get", configId]);
      return {
        policy_id: "pol-1",
        workflow_version_id: "wf-1",
        config_id: configId,
        version: 2,
        selected: true,
        configuration_matches: true,
        policy_hash: "a".repeat(64),
        workflow_hash: "b".repeat(64),
        created_by_user_id: "u-1",
        owner_principal: "user:u-1",
        agent_id: "ag-1",
        status: "published",
        runtime_enforced: true,
        runtime_hold_reason: null,
        policy: { default_mode: "prohibited", rules: [] },
        workflow: { name: "Intake workflow", steps: [] },
        pending: [],
        unverified_rule_ids: [],
      };
    },
    async saveDelegationPolicy(configId, body) {
      delegationCalls.push(["save", configId, body]);
      return {
        policy_id: "pol-2",
        workflow_version_id: "wf-2",
        config_id: configId,
        version: 3,
        selected: true,
        configuration_matches: true,
        policy_hash: "c".repeat(64),
        workflow_hash: "d".repeat(64),
        created_by_user_id: "u-1",
        owner_principal: "user:u-1",
        agent_id: "ag-1",
        status: "draft",
        runtime_enforced: false,
        runtime_hold_reason: null,
        policy: body.policy,
        workflow: body.workflow,
        pending: ["explicit_professional_publication"],
        unverified_rule_ids: [],
      };
    },
  };

  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(
      React.createElement(LiveAgentControls, {
        profile: {
          id: "p1",
          agent_id: "ag-1",
          agent_type: "lawyer",
          display_name: "Counsel",
          jurisdictions: ["uk"],
          practice_areas: ["contracts"],
          languages: ["en"],
          publication_state: "published",
          verified: true,
          paused_at: null,
          suspended_at: null,
        },
        draft: {
          state: "published",
          can_publish: true,
          revision: 4,
          scope: { jurisdictions: ["uk"], topics: ["contracts"] },
          config: { id: "cfg-live-3", version: 3, hash: "h", status: "published" },
          versions: [],
        },
        busy: false,
        onCommand: async () => {},
        onPause: async () => {},
        onResume: async () => {},
        delegationClient: mockDelegationClient,
      }),
    );
  });

  try {
    // Collapsed by default -> zero network calls until opened.
    assert.equal(delegationCalls.length, 0);

    await act(async () => {
      findButton(renderer.root, "Delegation policy").props.onClick();
    });
    assert.deepEqual(delegationCalls[0], ["get", "cfg-live-3"]);
    assert.match(textOf(renderer.toJSON()), /Version 2 · Status: published · Runtime enforced: yes/);

    const panel = renderer.root.findByProps({ "data-testid": "delegation-policy-panel" });
    const form = panel.findByType("form");
    await act(async () => {
      await form.props.onSubmit({ preventDefault() {} });
    });
    assert.equal(delegationCalls[1][0], "save");
    assert.equal(delegationCalls[1][1], "cfg-live-3");
    assert.equal(delegationCalls[1][2].expected_revision, 2);
    assert.match(textOf(renderer.toJSON()), /Delegation policy version 3 saved/);
  } finally {
    await act(async () => renderer.unmount());
  }
});
