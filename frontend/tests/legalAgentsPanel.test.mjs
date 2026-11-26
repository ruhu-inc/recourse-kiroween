import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);

function loadApiModule(apiStubs) {
  return loadSource("../src/lib/legalAgentsApi.ts", (id) =>
    id === "./api" ? apiStubs : require(id),
  );
}

function textContent(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textContent).join("");
  return textContent(node.children);
}

function makeAgent(overrides = {}) {
  return {
    id: "inst-1",
    agent_id: "agent-1",
    agent_type: "legal",
    owner_principal_id: "org:firm-1",
    profile_id: "prof-1",
    professional_agent_id: "prof-agent-1",
    task_type: "legal_research",
    display_name: "Northbridge Legal's legal research agent",
    client_attribution: "Northbridge Legal's AI legal agent",
    supplier: "platform",
    capability_version_id: "cap-v1",
    capability_version: "platform-legal-v1",
    capability_hash: "a".repeat(64),
    capability_state: "draft",
    task_type_state: "draft",
    enabled_scopes: [],
    inbox_key: "legal-inbox:agent-1",
    client_facing_channel: false,
    public_discoverable: false,
    is_credential: false,
    is_authority_grant: false,
    card_version: 1,
    status: "active",
    paused_at: null,
    suspended_at: null,
    ...overrides,
  };
}

function makeWorkOrder(overrides = {}) {
  return {
    id: "wo-1",
    revision: 1,
    owner_principal_id: "org:firm-1",
    instructing_agent_id: "prof-agent-1",
    instructing_user_id: "user-1",
    legal_agent_instance_id: "inst-1",
    legal_agent_id: "agent-1",
    task_type: "legal_drafting",
    task_type_version_id: "ttv-1",
    capability_version_id: "cap-v1",
    idempotency_key: "idem-1",
    matter_id: "matter-1",
    instruction: "Review indemnity cap and propose tracked redline.",
    represented_party: "Acme Buyer Ltd",
    jurisdiction: "uk",
    source_scope: "official",
    relevant_dates: {},
    desired_output: "redline_clause",
    input_scope_refs: {},
    resolved_manifest: {},
    policy_config_id: "cfg-1",
    policy_version: 1,
    policy_hash: "b".repeat(64),
    screening_id: "scr-1",
    screening_revision: 1,
    substantive_consent_id: "con-1",
    substantive_consent_revision: 1,
    authority_snapshot: {},
    authority_hash: "c".repeat(64),
    durable_task_id: "task-1",
    parent_task_id: null,
    max_delegation_depth: 0,
    max_clarification_rounds: 3,
    clarification_rounds_used: 0,
    clarifications: [],
    budget_max_tokens: 100000,
    budget_max_cost_usd_nanos: 500_000_000,
    budget_reserved_tokens: 100000,
    budget_reserved_cost_usd_nanos: 500_000_000,
    budget_used_tokens: 1200,
    budget_used_cost_usd_nanos: 500_000,
    deadline_at: "2026-12-01T17:00:00Z",
    expires_at: null,
    state: "working",
    state_reason: null,
    paused_at: null,
    cancelled_at: null,
    completed_at: null,
    late_results: [],
    ...overrides,
  };
}

function makeWorkProduct(overrides = {}) {
  return {
    id: "wp-1",
    revision: 1,
    work_order_id: "wo-1",
    work_order_revision: 2,
    product_version: 1,
    owner_principal_id: "org:firm-1",
    matter_id: "matter-1",
    legal_agent_instance_id: "inst-1",
    task_type: "legal_drafting",
    capability_version_id: "cap-v1",
    status: "complete",
    is_private: true,
    ai_prepared: true,
    human_reviewed: false,
    archived_inert: false,
    body: {
      summary: "Proposed revision aligns delivery SLA to 30 calendar days.",
      sections: [
        { title: "Clause 1 analysis", content: "14 days is shorter than standard supply lead time." },
      ],
      redlines: [
        { kind: "del", text: "14 days", author: "AI Legal Agent", comment: "Too tight for buyer." },
        { kind: "ins", text: "30 calendar days", author: "AI Legal Agent", comment: "Market SLA." },
      ],
    },
    evidence: [
      { citation: "Master Supply Agreement §1.2", quote: "Delivery window within 14 days." },
    ],
    validation_results: { citations_ok: true },
    limits: ["Scope limited to confirmed facts and reading v1."],
    unresolved_issues: ["Confirm force majeure carve-out with client counsel."],
    usage: { tokens_used: 1200, cost_usd_nanos: 500_000 },
    resolved_input_manifest: {},
    manifest_hash: "d".repeat(64),
    content_hash: "e".repeat(64),
    invalidated_at: null,
    invalidation_reason: null,
    has_docx_export: true,
    ...overrides,
  };
}

const dummyApi = {
  ApiError: class ApiError extends Error {
    constructor(status, message) {
      super(message);
      this.status = status;
    }
  },
  req: async () => [],
  reqRaw: async () => new Response(),
};

test("task-type labels cover all required legal agent task types and fallback cleanly", () => {
  const mod = loadApiModule(dummyApi);
  const expected = {
    document_review: "Document review",
    legal_research: "Legal research",
    citation_check: "Citation check",
    drafting: "Drafting",
    comparison: "Comparison",
    summary: "Summary",
    bulk_review: "Bulk review",
    web_research: "Web research",
    negotiation_support: "Negotiation support",
    filing_preparation: "Filing preparation",
    contract_review: "Contract review",
    document_summary: "Document summary",
    document_comparison: "Document comparison",
    legal_drafting: "Legal drafting",
  };
  for (const [key, label] of Object.entries(expected)) {
    assert.equal(mod.TASK_TYPE_LABELS[key], label);
    assert.equal(mod.getTaskTypeLabel(key), label);
  }
  assert.equal(mod.getTaskTypeLabel("custom_compliance_audit"), "Custom compliance audit");
  assert.equal(mod.getTaskTypeLabel("  "), "Unknown task");
});

test("honest capability status distinguishes draft, evaluated, enabled, paused, and suspended", () => {
  const mod = loadApiModule(dummyApi);

  const draft = mod.getCapabilityStatusInfo(
    makeAgent({ capability_state: "draft", task_type_state: "draft", status: "active" }),
  );
  assert.equal(draft.code, "draft");
  assert.equal(draft.canAcceptWorkOrders, false);
  assert.match(draft.badgeLabel, /Draft/i);
  assert.match(draft.badgeLabel, /not yet enabled/i);
  assert.match(draft.explanation, /not yet enabled/i);

  const evaluated = mod.getCapabilityStatusInfo(
    makeAgent({ capability_state: "enabled", task_type_state: "evaluated", status: "active" }),
  );
  assert.equal(evaluated.code, "evaluated");
  assert.equal(evaluated.canAcceptWorkOrders, false);
  assert.match(evaluated.badgeLabel, /not yet enabled/i);

  const suspended = mod.getCapabilityStatusInfo(
    makeAgent({ capability_state: "enabled", task_type_state: "enabled", status: "suspended" }),
  );
  assert.equal(suspended.code, "suspended");
  assert.equal(suspended.tone, "danger");
  assert.equal(suspended.canAcceptWorkOrders, false);
  assert.match(suspended.explanation, /Suspended by platform operator/i);

  const paused = mod.getCapabilityStatusInfo(
    makeAgent({
      capability_state: "enabled",
      task_type_state: "enabled",
      status: "paused",
      enabled_scopes: [{ jurisdiction: "uk", source_scope: "official" }],
    }),
  );
  assert.equal(paused.code, "paused");
  assert.equal(paused.tone, "warning");
  assert.equal(paused.canAcceptWorkOrders, false);

  const enabledNoScopes = mod.getCapabilityStatusInfo(
    makeAgent({
      capability_state: "enabled",
      task_type_state: "enabled",
      status: "active",
      enabled_scopes: [],
    }),
  );
  assert.equal(enabledNoScopes.canAcceptWorkOrders, false);
  assert.match(enabledNoScopes.badgeLabel, /no active scopes/i);

  const enabled = mod.getCapabilityStatusInfo(
    makeAgent({
      capability_state: "enabled",
      task_type_state: "enabled",
      status: "active",
      enabled_scopes: [{ jurisdiction: "uk", source_scope: "official" }],
    }),
  );
  assert.equal(enabled.code, "enabled");
  assert.equal(enabled.tone, "success");
  assert.equal(enabled.canAcceptWorkOrders, true);
  assert.match(enabled.explanation, /firm-private/i);
});

test("budget and token formatting handles nanos, sub-cent costs, and nulls accurately", () => {
  const mod = loadApiModule(dummyApi);

  assert.equal(mod.formatUsdNanos(null), "—");
  assert.equal(mod.formatUsdNanos(undefined), "—");
  assert.equal(mod.formatUsdNanos(0), "$0.00");
  assert.equal(mod.formatUsdNanos(50_000), "<$0.0001");
  assert.equal(mod.formatUsdNanos(500_000), "$0.0005");
  assert.equal(mod.formatUsdNanos(500_000_000), "$0.50");
  assert.equal(mod.formatUsdNanos(2_345_000_000), "$2.35");
  assert.equal(mod.usdToNanos(0.5), 500_000_000);
  assert.equal(mod.usdToNanos(0), null);
  assert.equal(mod.usdToNanos(-2), null);

  assert.equal(mod.formatTokenCount(100000), "100,000 tokens");
  assert.equal(mod.formatTokenCount(null), "—");
  assert.equal(
    mod.formatBudgetSummary(500_000, 500_000_000, 2_000_000_000),
    "Used $0.0005 · Reserved $0.50 · Cap $2.00",
  );
});

test("work product freshness badges reflect fresh, invalidated, and archived-inert states", () => {
  const mod = loadApiModule(dummyApi);

  const fresh = mod.getWorkProductFreshness(makeWorkProduct());
  assert.equal(fresh.isStale, false);
  assert.equal(fresh.canExportDocx, true);
  assert.equal(fresh.tone, "success");
  assert.equal(fresh.badgeLabel, "Fresh");

  const freshNoDocx = mod.getWorkProductFreshness(makeWorkProduct({ has_docx_export: false }));
  assert.equal(freshNoDocx.isStale, false);
  assert.equal(freshNoDocx.canExportDocx, false);

  const invalidated = mod.getWorkProductFreshness(
    makeWorkProduct({
      invalidated_at: "2026-11-21T02:00:00Z",
      invalidation_reason: "confirmed_fact_corrected",
    }),
  );
  assert.equal(invalidated.isStale, true);
  assert.equal(invalidated.canExportDocx, false);
  assert.equal(invalidated.tone, "danger");
  assert.equal(invalidated.badgeLabel, "Stale / Invalidated");
  assert.match(invalidated.explanation, /confirmed fact corrected/i);

  const inert = mod.getWorkProductFreshness(
    makeWorkProduct({
      archived_inert: true,
      invalidated_at: "2026-11-21T02:05:00Z",
      invalidation_reason: "late_result_after_cancelled",
    }),
  );
  assert.equal(inert.isStale, true);
  assert.equal(inert.isInert, true);
  assert.equal(inert.canExportDocx, false);
  assert.equal(inert.badgeLabel, "Archived inert");
});

test("DOCX filename sanitization prevents traversal, strips unsafe chars, and enforces .docx", () => {
  const mod = loadApiModule(dummyApi);

  assert.equal(
    mod.sanitizeDocxFilename('../../etc/passwd;rm -rf.docx', "wp-42"),
    "passwd-rm-rf.docx",
  );
  assert.equal(
    mod.sanitizeDocxFilename("Supply Agreement <Redline> v1", "wp-42"),
    "Supply-Agreement-Redline-v1.docx",
  );
  assert.equal(
    mod.sanitizeDocxFilename("   ....   ", "wp-42"),
    "work-product-wp-42.docx",
  );
  assert.equal(
    mod.sanitizeDocxFilename(null, "wp-99"),
    "work-product-wp-99.docx",
  );
  assert.equal(
    mod.parseContentDispositionFilename(
      'attachment; filename="work-product-wp-1-redline.docx"',
      "wp-1",
    ),
    "work-product-wp-1-redline.docx",
  );
  assert.equal(
    mod.parseContentDispositionFilename(
      "attachment; filename*=UTF-8''Redline%20Clause%201.docx",
      "wp-1",
    ),
    "Redline-Clause-1.docx",
  );
  assert.equal(
    mod.parseContentDispositionFilename(null, "wp-abc"),
    "work-product-wp-abc.docx",
  );
});

test("API client routes match backend legal_agents endpoints and strict request bodies", async () => {
  const calls = [];
  const mod = loadApiModule({
    ApiError: dummyApi.ApiError,
    req: async (method, path, body) => {
      calls.push({ kind: "req", method, path, body });
      return { ok: true };
    },
    reqRaw: async (method, path) => {
      calls.push({ kind: "reqRaw", method, path });
      return new Response(new Blob(["PK\x03\x04"]), {
        status: 200,
        headers: {
          "Content-Disposition": 'attachment; filename="work-product-wp-7-redline.docx"',
          "X-Reading-Hash": "hash-123",
          "X-Docx-Sha256": "sha-456",
          "X-Work-Product-Proposed-Only": "true",
          "X-Unsupported-Features": "nested_footnotes, embedded_macros",
        },
      });
    },
  });

  await mod.listLegalAgents("prof-1");
  await mod.provisionLegalAgent({ profile_id: "prof-1" });
  await mod.pauseLegalAgent("inst-1");
  await mod.resumeLegalAgent("inst-1");
  await mod.listWorkOrders({ matter_id: "m-1" });
  await mod.getWorkOrder("wo-1");
  await mod.createWorkOrder({
    profile_id: "prof-1",
    matter_id: "m-1",
    task_type: "legal_drafting",
    instruction: "Draft redline.",
    represented_party: "Buyer",
    jurisdiction: "uk",
    desired_output: "redline_clause",
    idempotency_key: "k-1",
  });
  await mod.cancelWorkOrder("wo-1");
  await mod.answerClarification("wo-1", { text: "Use English law." });
  await mod.getWorkProduct("wp-7");
  const docx = await mod.downloadWorkProductDocx("wp-7");

  assert.deepEqual(
    calls.map((c) => `${c.method} ${c.path}`),
    [
      "GET /v1/legal-agents?profile_id=prof-1",
      "POST /v1/legal-agents/provision",
      "POST /v1/legal-agents/inst-1/pause",
      "POST /v1/legal-agents/inst-1/resume",
      "GET /v1/legal-work-orders?matter_id=m-1",
      "GET /v1/legal-work-orders/wo-1",
      "POST /v1/legal-work-orders",
      "POST /v1/legal-work-orders/wo-1/cancel",
      "POST /v1/legal-work-orders/wo-1/clarifications",
      "GET /v1/legal-work-products/wp-7",
      "GET /v1/legal-work-products/wp-7/export-docx",
    ],
  );
  assert.deepEqual(calls[7].body, { reason: "cancelled_by_firm" });
  assert.deepEqual(calls[8].body, { direction: "answer", text: "Use English law." });
  assert.equal(docx.filename, "work-product-wp-7-redline.docx");
  assert.equal(docx.readingHash, "hash-123");
  assert.deepEqual(docx.unsupportedFeatures, ["nested_footnotes", "embedded_macros"]);
  assert.equal(docx.proposedOnly, true);
});

test("LegalAgentsPanel renders honest statuses, handles clarification & cancel, and inspects work product with DOCX export", async () => {
  const realApiMod = loadApiModule(dummyApi);
  const actions = [];
  let changedCount = 0;

  let agentsState = [
    makeAgent({
      id: "inst-draft",
      task_type: "legal_research",
      display_name: "Firm Research Agent",
      capability_state: "draft",
      task_type_state: "draft",
      status: "active",
    }),
    makeAgent({
      id: "inst-enabled",
      task_type: "legal_drafting",
      display_name: "Firm Drafting Agent",
      capability_state: "enabled",
      task_type_state: "enabled",
      status: "active",
      enabled_scopes: [{ jurisdiction: "uk", source_scope: "official" }],
    }),
    makeAgent({
      id: "inst-suspended",
      task_type: "citation_check",
      display_name: "Firm Citation Agent",
      capability_state: "suspended",
      task_type_state: "suspended",
      status: "suspended",
    }),
  ];

  let ordersState = [
    makeWorkOrder({
      id: "wo-clarify",
      task_type: "legal_drafting",
      state: "waiting_clarification",
      state_reason: "missing_governing_law",
      clarification_rounds_used: 1,
      clarifications: [
        {
          id: "c-1",
          round: 1,
          direction: "question",
          text: "Should liability cap exclude gross negligence?",
        },
      ],
    }),
    makeWorkOrder({
      id: "wo-done",
      task_type: "legal_drafting",
      state: "delivered",
      work_product_id: "wp-fresh",
    }),
    makeWorkOrder({
      id: "wo-stale",
      task_type: "contract_review",
      state: "delivered",
      work_product_id: "wp-stale",
    }),
  ];

  const productsById = {
    "wp-fresh": makeWorkProduct({ id: "wp-fresh", work_order_id: "wo-done" }),
    "wp-stale": makeWorkProduct({
      id: "wp-stale",
      work_order_id: "wo-stale",
      invalidated_at: "2026-11-21T03:00:00Z",
      invalidation_reason: "confirmed_fact_corrected",
    }),
  };

  const mockedLegalAgentsApi = {
    ...realApiMod,
    listLegalAgents: async () => agentsState,
    listWorkOrders: async () => ordersState,
    pauseLegalAgent: async (id) => {
      actions.push(["pause", id]);
      const next = { ...agentsState.find((a) => a.id === id), status: "paused" };
      agentsState = agentsState.map((a) => (a.id === id ? next : a));
      return next;
    },
    resumeLegalAgent: async (id) => {
      actions.push(["resume", id]);
      const next = { ...agentsState.find((a) => a.id === id), status: "active" };
      agentsState = agentsState.map((a) => (a.id === id ? next : a));
      return next;
    },
    answerClarification: async (orderId, body) => {
      actions.push(["clarify", orderId, body]);
      const updated = {
        ...ordersState.find((o) => o.id === orderId),
        state: "working",
        state_reason: null,
      };
      ordersState = ordersState.map((o) => (o.id === orderId ? updated : o));
      return updated;
    },
    cancelWorkOrder: async (orderId, reason) => {
      actions.push(["cancel", orderId, reason]);
      const updated = {
        ...ordersState.find((o) => o.id === orderId),
        state: "cancelled",
        state_reason: reason,
      };
      ordersState = ordersState.map((o) => (o.id === orderId ? updated : o));
      return updated;
    },
    getWorkProduct: async (productId) => {
      actions.push(["getWorkProduct", productId]);
      return productsById[productId];
    },
    downloadWorkProductDocx: async (productId) => {
      actions.push(["downloadDocx", productId]);
      return {
        blob: new Blob(["PK\x03\x04"]),
        filename: `work-product-${productId}-redline.docx`,
        readingHash: "rh-1",
        docxSha256: "sha-1",
        unsupportedFeatures: ["nested_footnotes"],
        proposedOnly: true,
      };
    },
  };

  const { LegalAgentsPanel } = loadSource("../src/components/LegalAgentsPanel.tsx", (id) =>
    id === "../lib/legalAgentsApi" ? mockedLegalAgentsApi : require(id),
  );

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(
      React.createElement(LegalAgentsPanel, {
        firmId: "firm-1",
        onChanged: () => {
          changedCount += 1;
        },
      }),
    );
  });

  try {
    const rendered = textContent(view.toJSON());
    // Honest capability copy: draft is clearly marked not yet enabled, suspended is marked operator-suspended.
    // The pill is short ("Draft"); the sentence beside it says it is not yet enabled.
    const draftCard = textContent(
      view.root.findByProps({ "data-testid": "legal-agent-card-legal_research" }),
    );
    assert.match(draftCard, /Draft/);
    assert.match(draftCard, /not yet enabled/);
    assert.match(rendered, /Operator suspended/);
    // Prominent firm-private banner is always rendered.
    assert.match(rendered, /Firm-private work product — never released directly to clients/);
    // Clarification question is visible inline.
    assert.match(rendered, /Should liability cap exclude gross negligence\?/);

    // Pause the enabled agent.
    const enabledCard = view.root.findByProps({ "data-testid": "legal-agent-card-legal_drafting" });
    const pauseBtn = enabledCard
      .findAllByType("button")
      .find((b) => textContent(b).includes("Pause"));
    await TestRenderer.act(async () => pauseBtn.props.onClick());
    assert.deepEqual(actions[0], ["pause", "inst-enabled"]);
    assert.equal(changedCount, 1);

    // Reply to clarification inline.
    const clarifyBox = view.root.findByProps({ "data-testid": "clarification-box-wo-clarify" });
    const textarea = clarifyBox.findByType("textarea");
    await TestRenderer.act(async () =>
      textarea.props.onChange({ target: { value: "Yes, carve out gross negligence." } }),
    );
    const clarifyForm = clarifyBox.findByType("form");
    await TestRenderer.act(async () =>
      clarifyForm.props.onSubmit({ preventDefault() {} }),
    );
    assert.deepEqual(actions[1], [
      "clarify",
      "wo-clarify",
      { direction: "answer", text: "Yes, carve out gross negligence." },
    ]);

    // Select delivered order with fresh work product -> loads work product & enables DOCX download.
    const doneCard = view.root.findByProps({ "data-testid": "work-order-card-wo-done" });
    const inspectFreshBtn = doneCard
      .findAllByType("button")
      .find((b) => textContent(b).includes("Inspect firm-private work product"));
    await TestRenderer.act(async () => inspectFreshBtn.props.onClick());

    const viewerText = textContent(view.root.findByProps({ "data-testid": "work-product-viewer" }));
    assert.match(viewerText, /Proposed revision aligns delivery SLA to 30 calendar days/);
    assert.match(viewerText, /Master Supply Agreement §1\.2/);
    assert.match(viewerText, /Confirm force majeure carve-out/);
    assert.match(viewerText, /30 calendar days/);
    assert.match(viewerText, /Fresh/);

    const downloadBtnFresh = view.root
      .findAllByType("button")
      .find((b) => textContent(b).includes("Download tracked-change .docx"));
    assert.equal(downloadBtnFresh.props.disabled, false);

    // Select delivered order with stale/invalidated work product -> blocks DOCX export and shows alert.
    const staleCard = view.root.findByProps({ "data-testid": "work-order-card-wo-stale" });
    const inspectStaleBtn = staleCard
      .findAllByType("button")
      .find((b) => textContent(b).includes("Inspect firm-private work product"));
    await TestRenderer.act(async () => inspectStaleBtn.props.onClick());

    const freshnessBanner = textContent(
      view.root.findByProps({ "data-testid": "work-product-freshness" }),
    );
    assert.match(freshnessBanner, /Stale \/ Invalidated/);
    assert.match(freshnessBanner, /confirmed fact corrected/i);

    const downloadBtnStale = view.root
      .findAllByType("button")
      .find((b) => textContent(b).includes("Download tracked-change .docx"));
    assert.equal(downloadBtnStale.props.disabled, true);

    // Filter work orders by status ("Delivered (2)") hides the non-delivered order.
    const deliveredFilterBtn = view.root
      .findAllByType("button")
      .find((b) => textContent(b).startsWith("Delivered ("));
    await TestRenderer.act(async () => deliveredFilterBtn.props.onClick());
    assert.equal(
      view.root.findAllByProps({ "data-testid": "work-order-card-wo-clarify" }).length,
      0,
    );
    assert.equal(
      view.root.findAllByProps({ "data-testid": "work-order-card-wo-done" }).length,
      1,
    );

    // Switch back to All and cancel the in-flight work order.
    const allFilterBtn = view.root
      .findAllByType("button")
      .find((b) => textContent(b).startsWith("All ("));
    await TestRenderer.act(async () => allFilterBtn.props.onClick());

    const clarifyOrderCard = view.root.findByProps({ "data-testid": "work-order-card-wo-clarify" });
    const cancelBtn = clarifyOrderCard
      .findAllByType("button")
      .find((b) => textContent(b).includes("Cancel work order"));
    await TestRenderer.act(async () => cancelBtn.props.onClick());
    assert.deepEqual(actions[actions.length - 1], [
      "cancel",
      "wo-clarify",
      "cancelled_by_firm",
    ]);
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("triggerBlobDownload creates an object URL, clicks a sanitized download link, and revokes the URL", async () => {
  const realApiMod = loadApiModule(dummyApi);
  const { triggerBlobDownload } = loadSource("../src/components/LegalAgentsPanel.tsx", (id) =>
    id === "../lib/legalAgentsApi" ? realApiMod : require(id),
  );

  const origCreate = URL.createObjectURL;
  const origRevoke = URL.revokeObjectURL;
  const origDocument = globalThis.document;

  const created = [];
  const revoked = [];
  let clicked = false;
  let removed = false;
  let appendedLink = null;

  URL.createObjectURL = (blob) => {
    created.push(blob);
    return "blob:test-docx-url";
  };
  URL.revokeObjectURL = (url) => {
    revoked.push(url);
  };
  globalThis.document = {
    createElement: (tag) => {
      assert.equal(tag, "a");
      return {
        href: "",
        download: "",
        rel: "",
        click() {
          clicked = true;
        },
        remove() {
          removed = true;
        },
      };
    },
    body: {
      appendChild(el) {
        appendedLink = el;
      },
    },
  };

  try {
    const blob = new Blob(["PK\x03\x04"]);
    triggerBlobDownload(blob, "work-product-wp-1-redline.docx");
    await new Promise((resolve) => setTimeout(resolve, 10));

    assert.equal(created.length, 1);
    assert.equal(appendedLink.href, "blob:test-docx-url");
    assert.equal(appendedLink.download, "work-product-wp-1-redline.docx");
    assert.equal(clicked, true);
    assert.equal(removed, true);
    assert.deepEqual(revoked, ["blob:test-docx-url"]);
  } finally {
    URL.createObjectURL = origCreate;
    URL.revokeObjectURL = origRevoke;
    globalThis.document = origDocument;
  }
});

test("a practice with no firm yet sees its empty lists, not 'Resource not accessible'", async () => {
  // On 2026-11-26 a new practice in production showed the raw 404 message above the empty state.
  const notFound = () => Promise.reject(Object.assign(new Error("Resource not accessible"), { status: 404 }));
  const realApiMod = loadApiModule({});
  const { LegalAgentsPanel } = loadSource("../src/components/LegalAgentsPanel.tsx", (id) =>
    id === "../lib/legalAgentsApi" ? { ...realApiMod, listLegalAgents: notFound, listWorkOrders: notFound } : require(id),
  );
  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(React.createElement(LegalAgentsPanel, { firmId: null, onChanged: () => {} }));
  });
  const rendered = textContent(view.toJSON());
  assert.doesNotMatch(rendered, /Resource not accessible/);
  assert.match(rendered, /No legal agents yet/);
  view.unmount();
});

test("other failures to load the lists are still shown", async () => {
  const failed = () => Promise.reject(Object.assign(new Error("The service is unavailable"), { status: 503 }));
  const realApiMod = loadApiModule({});
  const { LegalAgentsPanel } = loadSource("../src/components/LegalAgentsPanel.tsx", (id) =>
    id === "../lib/legalAgentsApi" ? { ...realApiMod, listLegalAgents: failed, listWorkOrders: async () => [] } : require(id),
  );
  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(React.createElement(LegalAgentsPanel, { firmId: null, onChanged: () => {} }));
  });
  assert.match(textContent(view.toJSON()), /The service is unavailable/);
  view.unmount();
});
