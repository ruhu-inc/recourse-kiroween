import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);

const HASH_1 = "1".repeat(64);
const HASH_2 = "2".repeat(64);
const HASH_3 = "3".repeat(64);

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

function loadPhasesApi(apiStubs = dummyApi) {
  return loadSource("../src/lib/legalAgentsPhasesApi.ts", (id) =>
    id === "./api" ? apiStubs : require(id),
  );
}

function textContent(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textContent).join("");
  return textContent(node.children);
}

function makeWorkPlan(overrides = {}) {
  return {
    id: "wpn-1",
    revision: 1,
    owner_principal_id: "org:firm-1",
    profile_id: "prof-1",
    professional_agent_id: "pa-1",
    matter_id: "matter-1",
    title: "Multi-step Housing Claim Plan",
    jurisdiction: "England & Wales",
    represented_party: "Tenant Client",
    status: "active",
    cost_label: "firm_internal_cost",
    currency: "GBP",
    estimated_cost_minor: 245,
    estimated_duration_seconds: 360,
    is_client_price: false,
    grants_authority: false,
    readable_by_legal_agents: false,
    requires_payment_before_start: false,
    quote_id: null,
    invoice_id: null,
    quoted_step_count: null,
    paused_at: null,
    cancelled_at: null,
    state_reason: null,
    steps: [
      {
        id: "wps-1",
        work_plan_id: "wpn-1",
        step_order: 1,
        task_type: "legal_research",
        instruction: "Research Housing Act 2004 deposit penalties.",
        desired_output: "legal_memo",
        source_scope: "official",
        relevant_dates: {},
        input_scope_refs: {},
        depends_on_step_ids: [],
        cost_label: "firm_internal_cost",
        estimated_cost_minor: 120,
        estimated_duration_seconds: 180,
        requires_payment_before_start: false,
        quote_id: null,
        invoice_id: null,
        work_order_id: null,
        work_product_id: null,
        status: "pending",
        blocked_reason: null,
      },
      {
        id: "wps-2",
        work_plan_id: "wpn-1",
        step_order: 2,
        task_type: "legal_drafting",
        instruction: "Draft pre-action letter from step 1 memo.",
        desired_output: "draft_letter",
        source_scope: "official",
        relevant_dates: {},
        input_scope_refs: {},
        depends_on_step_ids: ["wps-1"],
        cost_label: "firm_internal_cost",
        estimated_cost_minor: 125,
        estimated_duration_seconds: 180,
        requires_payment_before_start: false,
        quote_id: null,
        invoice_id: null,
        work_order_id: null,
        work_product_id: null,
        status: "pending",
        blocked_reason: null,
      },
    ],
    ...overrides,
  };
}

function makeBulkReview(overrides = {}) {
  return {
    id: "br-1",
    revision: 1,
    owner_principal_id: "org:firm-1",
    profile_id: "prof-1",
    matter_id: "matter-1",
    work_order_id: "wo-1",
    title: "Lease & Correspondence Bulk Set",
    set_version: 1,
    set_hash: HASH_1,
    screening_id: "scr-1",
    substantive_consent_id: "con-1",
    total_documents: 3,
    total_stages: 2,
    approved_stages: 1,
    current_stage: 1,
    stage_budget_minor: 500,
    estimated_cost_minor: 165,
    estimated_duration_seconds: 390,
    cost_label: "firm_internal_cost",
    is_sampled: false,
    sampling_label: null,
    conclusion_allowed: false,
    set_conclusion: null,
    status: "in_progress",
    max_delegation_depth: 0,
    coverage_counts: { read: 1, partial: 1, failed: 0, unread: 1 },
    documents: [
      {
        id: "cov-1",
        bulk_review_set_id: "br-1",
        document_id: "doc-1",
        document_version_id: "dv-1",
        document_sha256: HASH_1,
        stage_number: 1,
        coverage_status: "read",
        is_sampled: false,
        findings_summary: {},
        failure_reason: null,
      },
      {
        id: "cov-2",
        bulk_review_set_id: "br-1",
        document_id: "doc-2",
        document_version_id: "dv-2",
        document_sha256: HASH_2,
        stage_number: 1,
        coverage_status: "partial",
        is_sampled: false,
        findings_summary: {},
        failure_reason: "Pages 5-7 unreadable scan",
      },
      {
        id: "cov-3",
        bulk_review_set_id: "br-1",
        document_id: "doc-3",
        document_version_id: "dv-3",
        document_sha256: HASH_3,
        stage_number: 2,
        coverage_status: "unread",
        is_sampled: false,
        findings_summary: {},
        failure_reason: null,
      },
    ],
    ...overrides,
  };
}

function makeWebFinding(overrides = {}) {
  return {
    id: "wf-1",
    revision: 1,
    owner_principal_id: "org:firm-1",
    matter_id: "matter-1",
    work_order_id: "wo-1",
    minimized_query: "Housing Act 2004 section 213 deposit protection",
    redactions: ["party_name"],
    jurisdiction: "UK",
    title: "GOV.UK Tenancy Deposit Guidance",
    snippet: "Deposits must be protected within 30 days of receipt.",
    url: "https://www.gov.uk/tenancy-deposit-protection",
    url_source: "search_adapter",
    source_api: "google_search_grounding",
    retrieved_at: "2026-11-20T10:00:00Z",
    content_sha256: HASH_1,
    rights_note: "public_web_unverified_rights",
    provenance_class: "untrusted_web_finding",
    is_official_authority: false,
    corpus_identifier: null,
    requires_exact_human_review: true,
    verified_by_professional_id: null,
    verified_at: null,
    verification_notes: null,
    ...overrides,
  };
}

function makeNegotiationAuthority(overrides = {}) {
  return {
    id: "neg-auth-1",
    revision: 1,
    owner_principal_id: "org:firm-1",
    profile_id: "prof-1",
    professional_agent_id: "pa-1",
    matter_id: "matter-1",
    client_user_id: "client-1",
    engagement_reference: "ENG-101",
    counterparty_name: "Marlowe Lettings Ltd",
    approved_channel: "firm_email_gateway",
    objectives: ["Recover full deposit", "Statutory penalty"],
    limits: {},
    allowed_concessions: ["14-day instalment"],
    excluded_terms: ["Gagging clause"],
    expires_at: "2026-12-31T17:00:00Z",
    authority_hash: HASH_1,
    client_approved_hash: HASH_1,
    client_approved_at: "2026-11-19T12:00:00Z",
    status: "active",
    revoked_at: null,
    ...overrides,
  };
}

function makeNegotiationPosition(overrides = {}) {
  return {
    id: "neg-pos-1",
    revision: 1,
    negotiation_authority_id: "neg-auth-1",
    owner_principal_id: "org:firm-1",
    matter_id: "matter-1",
    work_order_id: "wo-1",
    position_kind: "settlement_offer",
    summary: "Settlement offer of £2,900 within 14 days",
    terms_body: { amount_minor: 290000, currency: "GBP" },
    terms_hash: HASH_2,
    action_mode: "human_required",
    is_binding_or_settlement: true,
    client_exact_approval_hash: null,
    client_approved_by_user_id: null,
    client_approved_at: null,
    professional_exact_approval_id: "lawyer-1",
    professional_approved_hash: HASH_2,
    professional_approved_at: "2026-11-20T09:00:00Z",
    channel: "firm_email_gateway",
    channel_approved: true,
    external_contact_blocked: true,
    drafted_by_agent_type: "legal",
    dispatched_by_actor_type: null,
    dispatched_by_user_id: null,
    dispatched_at: null,
    outbox_receipt_reference: null,
    client_visible_receipt: true,
    status: "awaiting_approvals",
    ...overrides,
  };
}

function makeFilingPackage(overrides = {}) {
  return {
    id: "fp-1",
    revision: 1,
    owner_principal_id: "org:firm-1",
    profile_id: "prof-1",
    professional_agent_id: "pa-1",
    matter_id: "matter-1",
    client_user_id: "client-1",
    work_order_id: "wo-1",
    engagement_reference: "ENG-101",
    forum: "County Court Money Claims Centre",
    jurisdiction: "England & Wales",
    title: "Part 8 Claim Form (N208)",
    forms_and_bundles: [],
    checklist: [],
    package_hash: HASH_3,
    computed_deadline_at: "2026-12-15T16:00:00Z",
    deadline_status: "unconfirmed_candidate",
    filing_fee_minor: 33200,
    filing_fee_currency: "GBP",
    fee_authority_reference: "FEE-AUTH-1",
    client_authorized_hash: HASH_3,
    client_authorized_at: "2026-11-20T10:00:00Z",
    professional_approved_hash: null,
    professional_approved_by_user_id: null,
    professional_approved_at: null,
    professional_confirmed_forum_deadline_fees: false,
    status: "client_authorized",
    submissions: [
      {
        id: "fsub-1",
        revision: 1,
        filing_package_id: "fp-1",
        owner_principal_id: "org:firm-1",
        matter_id: "matter-1",
        action_mode: "human_required",
        action_identity: "act-uncertain-1",
        package_hash: HASH_3,
        submission_channel: "verified_forum_adapter",
        submitted_by_user_id: "lawyer-1",
        receipt_reference: null,
        status: "uncertain",
        submitted_at: "2026-11-20T11:00:00Z",
        reconciled_at: null,
        reconciliation_notes: null,
      },
    ],
    ...overrides,
  };
}

// ============================================================================
// 1. API Client Route Parity & Integer Minor-Unit Runtime Guards
// ============================================================================

test("legalAgentsPhasesApi covers all backend routes with strict request bodies and integer guards", async () => {
  const calls = [];
  const mod = loadPhasesApi({
    ApiError: dummyApi.ApiError,
    req: async (method, path, body) => {
      calls.push({ method, path, body });
      return {};
    },
  });

  // Work Plans
  await mod.listWorkPlans({ matter_id: "m-1" });
  await mod.createWorkPlan({
    profile_id: "p1",
    matter_id: "m-1",
    title: "Plan",
    jurisdiction: "uk",
    represented_party: "Client",
    quoted_step_count: 2,
    steps: [{ task_type: "legal_research", instruction: "Do X", desired_output: "memo" }],
  });
  await mod.getWorkPlan("wpn-1");
  await mod.getWorkPlanBillingEstimate("wpn-1");
  await mod.startWorkPlanStep("wpn-1", "wps-1", { idempotency_key: "idem-1" });
  await mod.pauseWorkPlan("wpn-1", "hold");
  await mod.cancelWorkPlan("wpn-1", "done");

  // Bulk Review
  await mod.createBulkReview({
    profile_id: "p1",
    matter_id: "m-1",
    title: "Set",
    document_ids: ["d1", "d2"],
    total_stages: 2,
    stage_budget_minor: 500,
  });
  await mod.getBulkReview("br-1");
  await mod.approveBulkReviewStage("br-1", 1);
  await mod.recordBulkDocumentCoverage("br-1", "d1", { coverage_status: "read" });
  await mod.concludeBulkReview("br-1", "All clear.");

  // Web Research
  await mod.executeWebResearch({ work_order_id: "wo-1", query: "deposit", limit: 5 });
  await mod.listWebResearchFindings({ work_order_id: "wo-1" });
  await mod.getWebResearchFinding("wf-1");
  await mod.verifyWebResearchFinding("wf-1", "Checked official statute.");

  // Negotiations
  await mod.createNegotiationAuthority({
    profile_id: "p1",
    matter_id: "m-1",
    engagement_reference: "ENG-1",
    counterparty_name: "Opp",
    objectives: ["Recover deposit"],
    expires_at: "2026-12-31T00:00:00Z",
  });
  await mod.getNegotiationAuthority("na-1");
  await mod.clientApproveNegotiationAuthority("na-1", HASH_1);
  await mod.revokeNegotiationAuthority("na-1");
  await mod.draftNegotiationPosition("na-1", {
    position_kind: "settlement_offer",
    summary: "Offer",
    is_binding_or_settlement: true,
    action_mode: "human_required",
  });
  await mod.getNegotiationPosition("np-1");
  await mod.clientApproveNegotiationPosition("np-1", HASH_2);
  await mod.professionalApproveNegotiationPosition("np-1", {
    expected_terms_hash: HASH_2,
    approved_channel: "firm_email_gateway",
  });
  await mod.dispatchNegotiationPosition("np-1", { actor_type: "professional_human" });

  // Filings
  await mod.createFilingPackage({
    profile_id: "p1",
    matter_id: "m-1",
    engagement_reference: "ENG-1",
    forum: "County Court",
    jurisdiction: "uk",
    title: "N208",
    filing_fee_minor: 33200,
    filing_fee_currency: "GBP",
  });
  await mod.getFilingPackage("fp-1");
  await mod.clientAuthorizeFilingPackage("fp-1", { expected_package_hash: HASH_3 });
  await mod.professionalApproveFilingPackage("fp-1", {
    expected_package_hash: HASH_3,
    confirm_forum_deadline_fees: true,
  });
  await mod.submitFilingPackage("fp-1", {
    action_identity: "act-1",
    submission_channel: "manual_with_receipt",
    receipt_reference: "RCPT-1",
  });
  await mod.reconcileFilingSubmission("fsub-1", {
    reconciled_status: "confirmed",
    receipt_reference: "RCPT-1",
  });

  assert.deepEqual(
    calls.map((c) => `${c.method} ${c.path}`),
    [
      "GET /v1/legal-work-plans?matter_id=m-1",
      "POST /v1/legal-work-plans",
      "GET /v1/legal-work-plans/wpn-1",
      "GET /v1/legal-work-plans/wpn-1/billing-estimate",
      "POST /v1/legal-work-plans/wpn-1/steps/wps-1/start",
      "POST /v1/legal-work-plans/wpn-1/pause",
      "POST /v1/legal-work-plans/wpn-1/cancel",
      "POST /v1/legal-bulk-reviews",
      "GET /v1/legal-bulk-reviews/br-1",
      "POST /v1/legal-bulk-reviews/br-1/approve-stage",
      "POST /v1/legal-bulk-reviews/br-1/documents/d1/coverage",
      "POST /v1/legal-bulk-reviews/br-1/conclude",
      "POST /v1/legal-web-research/execute",
      "GET /v1/legal-web-research/findings?work_order_id=wo-1",
      "GET /v1/legal-web-research/findings/wf-1",
      "POST /v1/legal-web-research/findings/wf-1/verify",
      "POST /v1/negotiations/authorities",
      "GET /v1/negotiations/authorities/na-1",
      "POST /v1/negotiations/authorities/na-1/client-approve",
      "POST /v1/negotiations/authorities/na-1/revoke",
      "POST /v1/negotiations/authorities/na-1/positions",
      "GET /v1/negotiations/positions/np-1",
      "POST /v1/negotiations/positions/np-1/client-approve",
      "POST /v1/negotiations/positions/np-1/professional-approve",
      "POST /v1/negotiations/positions/np-1/dispatch",
      "POST /v1/filings/packages",
      "GET /v1/filings/packages/fp-1",
      "POST /v1/filings/packages/fp-1/client-authorize",
      "POST /v1/filings/packages/fp-1/professional-approve",
      "POST /v1/filings/packages/fp-1/submissions",
      "POST /v1/filings/submissions/fsub-1/reconcile",
    ],
  );

  // submitFilingPackage defaults action_mode to human_required
  assert.equal(calls[29].body.action_mode, "human_required");

  // StrictInt guards reject floats / negatives before hitting the network
  await assert.rejects(
    () =>
      mod.createBulkReview({
        profile_id: "p1",
        matter_id: "m-1",
        title: "Bad budget",
        document_ids: ["d1"],
        stage_budget_minor: 12.5,
      }),
    /non-negative integer/i,
  );
  await assert.rejects(
    () =>
      mod.createFilingPackage({
        profile_id: "p1",
        matter_id: "m-1",
        engagement_reference: "E1",
        forum: "Court",
        jurisdiction: "uk",
        title: "Bad fee",
        filing_fee_minor: -10,
      }),
    /non-negative integer/i,
  );
  await assert.rejects(
    () => mod.approveBulkReviewStage("br-1", 0),
    /positive integer/i,
  );
});

// ============================================================================
// 2. Domain Safety Invariant Helpers
// ============================================================================

test("domain helpers enforce firm_internal_cost, bulk 100% read gate, untrusted web warning, dual approval, and unconfirmed deadline", () => {
  const mod = loadPhasesApi();

  // Internal cost formatting strictly displays firm_internal_cost and never client price
  const costText = mod.formatFirmInternalCost(245, "GBP", "firm_internal_cost");
  assert.match(costText, /firm_internal_cost/);
  assert.match(costText, /£2\.45 GBP/);
  assert.match(costText, /not a client price/i);

  // Bulk review gate blocks partial/unread/failed and sampled sets
  const partialGate = mod.evaluateBulkReviewConclusionGate(makeBulkReview());
  assert.equal(partialGate.allowed, false);
  assert.deepEqual(partialGate.counts, { read: 1, partial: 1, failed: 0, unread: 1 });
  assert.match(partialGate.reason, /100% of documents are read/i);

  const sampledGate = mod.evaluateBulkReviewConclusionGate(
    makeBulkReview({
      is_sampled: true,
      sampling_label: "10% sample",
      conclusion_allowed: false,
      coverage_counts: { read: 3, partial: 0, failed: 0, unread: 0 },
    }),
  );
  assert.equal(sampledGate.allowed, false);
  assert.match(sampledGate.reason, /sampled/i);

  const fullGate = mod.evaluateBulkReviewConclusionGate(
    makeBulkReview({
      conclusion_allowed: true,
      coverage_counts: { read: 3, partial: 0, failed: 0, unread: 0 },
    }),
  );
  assert.equal(fullGate.allowed, true);

  // Untrusted web finding always carries required warning even after verification
  const unverifiedWeb = mod.getWebFindingSafetyInfo(makeWebFinding());
  assert.equal(
    unverifiedWeb.warning,
    "Untrusted web finding — requires professional verification; never official legal authority",
  );
  assert.equal(unverifiedWeb.isVerified, false);

  const verifiedWeb = mod.getWebFindingSafetyInfo(
    makeWebFinding({
      verified_by_professional_id: "lawyer-1",
      verified_at: "2026-11-20T12:00:00Z",
    }),
  );
  assert.equal(
    verifiedWeb.warning,
    "Untrusted web finding — requires professional verification; never official legal authority",
  );
  assert.equal(verifiedWeb.isVerified, true);

  // Negotiation dual approval blocks binding/settlement until both exact hashes match
  const pendingDual = mod.getNegotiationDualApprovalStatus(makeNegotiationPosition());
  assert.equal(pendingDual.requiresDualApproval, true);
  assert.equal(pendingDual.clientApprovedExact, false);
  assert.equal(pendingDual.professionalApprovedExact, true);
  assert.equal(pendingDual.canDispatch, false);
  assert.equal(pendingDual.legalAgentContactBlocked, true);

  const completeDual = mod.getNegotiationDualApprovalStatus(
    makeNegotiationPosition({
      client_exact_approval_hash: HASH_2,
      client_approved_at: "2026-11-20T12:30:00Z",
    }),
  );
  assert.equal(completeDual.dualApprovalComplete, true);
  assert.equal(completeDual.canDispatch, true);

  // Filing deadline badge & submission gate
  const unconfirmed = mod.getFilingDeadlineInfo(makeFilingPackage());
  assert.equal(unconfirmed.isConfirmed, false);
  assert.equal(unconfirmed.badgeLabel, "Unconfirmed candidate deadline");

  const gateBlocked = mod.getFilingSubmissionGate(makeFilingPackage());
  assert.equal(gateBlocked.readyToSubmit, false);
  assert.ok(gateBlocked.missingReasons.length >= 2);

  const readyPkg = makeFilingPackage({
    deadline_status: "confirmed",
    professional_approved_hash: HASH_3,
    professional_approved_at: "2026-11-20T13:00:00Z",
    professional_confirmed_forum_deadline_fees: true,
    status: "ready_to_submit",
  });
  assert.equal(mod.getFilingDeadlineInfo(readyPkg).isConfirmed, true);
  assert.equal(mod.getFilingSubmissionGate(readyPkg).readyToSubmit, true);
});

// ============================================================================
// 3. LegalAgentsPhasesPanel Component Tests (all 5 workflows)
// ============================================================================

test("LegalAgentsPhasesPanel renders Work Plans with firm_internal_cost, billing estimate, step start, and pause", async () => {
  const realMod = loadPhasesApi();
  let plan = makeWorkPlan();
  const calls = [];

  const mockedPhasesApi = {
    ...realMod,
    listWorkPlans: async () => [plan],
    getWorkPlan: async () => plan,
    getWorkPlanBillingEstimate: async (planId) => {
      calls.push(["estimate", planId]);
      return {
        work_plan_id: planId,
        work_plan_revision: 1,
        matter_id: "matter-1",
        cost_label: "firm_internal_cost",
        is_client_price: false,
        creates_or_sends_quote: false,
        currency: "GBP",
        estimated_cost_minor: 245,
        estimated_duration_seconds: 360,
        step_estimates: [
          {
            step_id: "wps-1",
            step_order: 1,
            task_type: "legal_research",
            cost_label: "firm_internal_cost",
            estimated_cost_minor: 120,
            estimated_duration_seconds: 180,
          },
        ],
      };
    },
    startWorkPlanStep: async (planId, stepId, body) => {
      calls.push(["startStep", planId, stepId, body.caller_is_legal_agent]);
      plan = {
        ...plan,
        steps: plan.steps.map((s) =>
          s.id === stepId ? { ...s, status: "running", work_order_id: "wo-new-1" } : s,
        ),
      };
      return {
        work_plan_id: planId,
        work_plan_status: "active",
        step: plan.steps[0],
        work_order_id: "wo-new-1",
        durable_task_id: "dt-new-1",
      };
    },
    pauseWorkPlan: async (planId, reason) => {
      calls.push(["pause", planId, reason]);
      plan = { ...plan, status: "paused", paused_at: "2026-11-21T01:00:00Z" };
      return plan;
    },
  };

  const { LegalAgentsPhasesPanel } = loadSource(
    "../src/components/LegalAgentsPhasesPanel.tsx",
    (id) => (id === "../lib/legalAgentsPhasesApi" ? mockedPhasesApi : require(id)),
  );

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(
      React.createElement(LegalAgentsPhasesPanel, {
        firmId: "firm-1",
        profileId: "prof-1",
        matterId: "matter-1",
        initialTab: "work_plans",
      }),
    );
  });

  try {
    const rendered = textContent(view.toJSON());
    assert.match(rendered, /firm_internal_cost/);
    assert.match(rendered, /never a client price/i);
    assert.match(rendered, /Grants no authority/);
    assert.match(rendered, /Hidden from legal agents/);

    // Inspect billing estimate
    const estBtn = view.root
      .findAllByType("button")
      .find((b) => textContent(b).includes("Inspect internal cost estimate"));
    await TestRenderer.act(async () => estBtn.props.onClick());
    assert.deepEqual(calls[0], ["estimate", "wpn-1"]);
    const estCard = textContent(view.root.findByProps({ "data-testid": "work-plan-estimate-wpn-1" }));
    assert.match(estCard, /firm_internal_cost/);
    assert.match(estCard, /Does not create or send a client quote/);

    // Start step 1
    const step1 = view.root.findByProps({ "data-testid": "work-plan-step-wps-1" });
    const startBtn = step1.findAllByType("button").find((b) => textContent(b).includes("Start step"));
    await TestRenderer.act(async () => startBtn.props.onClick());
    assert.deepEqual(calls[1], ["startStep", "wpn-1", "wps-1", false]);

    // Pause plan
    const pauseBtn = view.root
      .findAllByType("button")
      .find((b) => textContent(b).includes("Pause plan"));
    await TestRenderer.act(async () => pauseBtn.props.onClick());
    assert.deepEqual(calls[2], ["pause", "wpn-1", "paused_by_firm"]);
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("LegalAgentsPhasesPanel Bulk Review displays coverage counts, blocks conclusion until 100% read, then unlocks", async () => {
  const realMod = loadPhasesApi();
  let reviewSet = makeBulkReview();
  const concluded = [];

  const mockedPhasesApi = {
    ...realMod,
    listWorkPlans: async () => [],
    getBulkReview: async () => reviewSet,
    recordBulkDocumentCoverage: async (_setId, docId, body) => {
      const updatedDocs = reviewSet.documents.map((d) =>
        d.document_id === docId ? { ...d, coverage_status: body.coverage_status } : d,
      );
      const counts = { unread: 0, read: 0, partial: 0, failed: 0 };
      for (const d of updatedDocs) counts[d.coverage_status] += 1;
      reviewSet = {
        ...reviewSet,
        documents: updatedDocs,
        coverage_counts: counts,
        conclusion_allowed: !reviewSet.is_sampled && counts.read === reviewSet.total_documents,
      };
      return {
        bulk_review_set: reviewSet,
        document_coverage: updatedDocs.find((d) => d.document_id === docId),
      };
    },
    concludeBulkReview: async (setId, text) => {
      concluded.push([setId, text]);
      reviewSet = { ...reviewSet, set_conclusion: text, status: "completed" };
      return reviewSet;
    },
  };

  const { LegalAgentsPhasesPanel } = loadSource(
    "../src/components/LegalAgentsPhasesPanel.tsx",
    (id) => (id === "../lib/legalAgentsPhasesApi" ? mockedPhasesApi : require(id)),
  );

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(
      React.createElement(LegalAgentsPhasesPanel, {
        initialTab: "bulk_review",
        initialBulkReviewSetId: "br-1",
      }),
    );
  });

  try {
    // Shows per-document coverage counts and blocks conclusion while partial/unread exist
    const countsText = textContent(view.root.findByProps({ "data-testid": "bulk-coverage-counts" }));
    assert.match(countsText, /Read1/);
    assert.match(countsText, /Partial1/);
    assert.match(countsText, /Failed0/);
    assert.match(countsText, /Unread1/);

    const gateText = textContent(view.root.findByProps({ "data-testid": "bulk-conclusion-gate" }));
    assert.match(gateText, /Conclusion blocked/i);
    assert.match(gateText, /100% of documents are read/i);

    const conclusionForm = view.root.findByProps({ "data-testid": "bulk-conclusion-form" });
    const submitBefore = conclusionForm.findByType("button");
    assert.equal(submitBefore.props.disabled, true);

    // Mark doc-2 and doc-3 as read
    for (const docId of ["doc-2", "doc-3"]) {
      const row = view.root.findByProps({ "data-testid": `bulk-doc-row-${docId}` });
      const select = row.findByType("select");
      await TestRenderer.act(async () => select.props.onChange({ target: { value: "read" } }));
      const updateBtn = row.findAllByType("button").find((b) => textContent(b).includes("Update coverage"));
      await TestRenderer.act(async () => updateBtn.props.onClick());
    }

    const gateAfter = textContent(view.root.findByProps({ "data-testid": "bulk-conclusion-gate" }));
    assert.match(gateAfter, /100% read — conclusion allowed/i);

    const textarea = view.root
      .findByProps({ "data-testid": "bulk-conclusion-form" })
      .findByType("textarea");
    await TestRenderer.act(async () =>
      textarea.props.onChange({ target: { value: "All three documents verified clean." } }),
    );
    await TestRenderer.act(async () =>
      view.root
        .findByProps({ "data-testid": "bulk-conclusion-form" })
        .props.onSubmit({ preventDefault() {} }),
    );
    assert.deepEqual(concluded, [["br-1", "All three documents verified clean."]]);
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("LegalAgentsPhasesPanel Web Research warns every finding is untrusted and verifies finding notes", async () => {
  const realMod = loadPhasesApi();
  let findings = [makeWebFinding()];
  const verifiedCalls = [];

  const mockedPhasesApi = {
    ...realMod,
    listWorkPlans: async () => [],
    listWebResearchFindings: async () => findings,
    verifyWebResearchFinding: async (findingId, notes) => {
      verifiedCalls.push([findingId, notes]);
      findings = findings.map((f) =>
        f.id === findingId
          ? {
              ...f,
              verified_by_professional_id: "lawyer-1",
              verified_at: "2026-11-21T02:00:00Z",
              verification_notes: notes,
            }
          : f,
      );
      return findings[0];
    },
  };

  const { LegalAgentsPhasesPanel } = loadSource(
    "../src/components/LegalAgentsPhasesPanel.tsx",
    (id) => (id === "../lib/legalAgentsPhasesApi" ? mockedPhasesApi : require(id)),
  );

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(
      React.createElement(LegalAgentsPhasesPanel, { initialTab: "web_research" }),
    );
  });

  try {
    const warnings = view.root.findAllByProps({ "data-testid": "web-finding-untrusted-warning" });
    assert.equal(warnings.length, 1);
    assert.match(
      textContent(warnings[0]),
      /Untrusted web finding — requires professional verification; never official legal authority/,
    );

    const verifyForm = view.root.findByProps({ "data-testid": "verify-web-finding-form-wf-1" });
    const input = verifyForm.findByType("input");
    await TestRenderer.act(async () =>
      input.props.onChange({ target: { value: "Cross-checked against Housing Act 2004 s.213." } }),
    );
    await TestRenderer.act(async () => verifyForm.props.onSubmit({ preventDefault() {} }));

    assert.deepEqual(verifiedCalls, [
      ["wf-1", "Cross-checked against Housing Act 2004 s.213."],
    ]);
    // Warning persists even after professional verification
    const warningAfter = view.root.findByProps({ "data-testid": "web-finding-untrusted-warning" });
    assert.match(
      textContent(warningAfter),
      /Untrusted web finding — requires professional verification; never official legal authority/,
    );
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("LegalAgentsPhasesPanel Negotiation displays no-direct-contact banner, dual approval gate, and blocks legal_agent dispatch", async () => {
  const realMod = loadPhasesApi();
  const authority = makeNegotiationAuthority();
  let position = makeNegotiationPosition();
  const dispatchCalls = [];

  const mockedPhasesApi = {
    ...realMod,
    listWorkPlans: async () => [],
    getNegotiationAuthority: async () => authority,
    getNegotiationPosition: async () => position,
    clientApproveNegotiationPosition: async (_id, expectedHash) => {
      assert.equal(expectedHash, HASH_2);
      position = {
        ...position,
        client_exact_approval_hash: HASH_2,
        client_approved_by_user_id: "client-1",
        client_approved_at: "2026-11-21T02:10:00Z",
        status: "approved",
      };
      return position;
    },
    dispatchNegotiationPosition: async (id, body) => {
      dispatchCalls.push([id, body]);
      position = {
        ...position,
        status: "dispatched",
        dispatched_by_actor_type: body.actor_type,
        dispatched_at: "2026-11-21T02:15:00Z",
      };
      return position;
    },
  };

  const { LegalAgentsPhasesPanel } = loadSource(
    "../src/components/LegalAgentsPhasesPanel.tsx",
    (id) => (id === "../lib/legalAgentsPhasesApi" ? mockedPhasesApi : require(id)),
  );

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(
      React.createElement(LegalAgentsPhasesPanel, {
        initialTab: "negotiation",
        initialNegotiationAuthorityId: "neg-auth-1",
        initialNegotiationPositionId: "neg-pos-1",
      }),
    );
  });

  try {
    const banner = textContent(
      view.root.findByProps({ "data-testid": "negotiation-no-direct-contact-banner" }),
    );
    assert.match(banner, /Legal agents never communicate directly with counterparties/);

    // Dual approval status shows pending client exact approval -> dispatch button disabled
    const dualBanner = textContent(
      view.root.findByProps({ "data-testid": "negotiation-dual-approval-status" }),
    );
    assert.match(dualBanner, /Dual client \+ professional exact-terms approval/i);
    assert.match(dualBanner, /pending: client exact-terms approval/i);

    const dispatchForm = view.root.findByProps({ "data-testid": "dispatch-negotiation-form" });
    // Actor dropdown NEVER includes legal_agent
    const actorOptions = dispatchForm
      .findByType("select")
      .findAllByType("option")
      .map((opt) => opt.props.value);
    assert.deepEqual(actorOptions, ["professional_human", "professional_agent"]);

    const dispatchBtnBefore = dispatchForm
      .findAllByType("button")
      .find((b) => textContent(b).includes("Dispatch position"));
    assert.equal(dispatchBtnBefore.props.disabled, true);

    // Client approves exact terms -> unlocks dispatch
    const clientApproveBtn = view.root
      .findAllByType("button")
      .find((b) => textContent(b).includes("Client approve exact terms"));
    await TestRenderer.act(async () => clientApproveBtn.props.onClick());

    const dispatchBtnAfter = view.root
      .findByProps({ "data-testid": "dispatch-negotiation-form" })
      .findAllByType("button")
      .find((b) => textContent(b).includes("Dispatch position"));
    assert.equal(dispatchBtnAfter.props.disabled, false);

    await TestRenderer.act(async () =>
      view.root
        .findByProps({ "data-testid": "dispatch-negotiation-form" })
        .props.onSubmit({ preventDefault() {} }),
    );
    assert.equal(dispatchCalls.length, 1);
    assert.equal(dispatchCalls[0][1].actor_type, "professional_human");
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("LegalAgentsPhasesPanel Filing badges unconfirmed candidate deadline, enforces human-required submission, and reconciles uncertain filing", async () => {
  const realMod = loadPhasesApi();
  let pkg = makeFilingPackage();
  const calls = [];

  const mockedPhasesApi = {
    ...realMod,
    listWorkPlans: async () => [],
    getFilingPackage: async () => pkg,
    professionalApproveFilingPackage: async (_id, body) => {
      calls.push(["profApprove", body]);
      pkg = {
        ...pkg,
        professional_approved_hash: body.expected_package_hash,
        professional_approved_at: "2026-11-21T03:00:00Z",
        professional_confirmed_forum_deadline_fees: Boolean(body.confirm_forum_deadline_fees),
        deadline_status: body.confirm_forum_deadline_fees
          ? "confirmed"
          : "unconfirmed_candidate",
        status: body.confirm_forum_deadline_fees ? "ready_to_submit" : pkg.status,
      };
      return pkg;
    },
    submitFilingPackage: async (_id, body) => {
      calls.push(["submit", body]);
      const created = {
        id: "fsub-2",
        revision: 1,
        filing_package_id: pkg.id,
        owner_principal_id: pkg.owner_principal_id,
        matter_id: pkg.matter_id,
        action_mode: body.action_mode,
        action_identity: body.action_identity,
        package_hash: pkg.package_hash,
        submission_channel: body.submission_channel,
        submitted_by_user_id: "lawyer-1",
        receipt_reference: body.receipt_reference ?? null,
        status: body.initial_status ?? "submitted",
        submitted_at: "2026-11-21T03:05:00Z",
        reconciled_at: null,
        reconciliation_notes: null,
        replayed: false,
      };
      pkg = { ...pkg, status: "submitted", submissions: [created, ...pkg.submissions] };
      return created;
    },
    reconcileFilingSubmission: async (subId, body) => {
      calls.push(["reconcile", subId, body]);
      pkg = {
        ...pkg,
        submissions: pkg.submissions.map((s) =>
          s.id === subId
            ? {
                ...s,
                status: body.reconciled_status,
                receipt_reference: body.receipt_reference ?? s.receipt_reference,
                reconciliation_notes: body.reconciliation_notes ?? null,
                reconciled_at: "2026-11-21T03:10:00Z",
              }
            : s,
        ),
      };
      return pkg.submissions.find((s) => s.id === subId);
    },
  };

  const { LegalAgentsPhasesPanel } = loadSource(
    "../src/components/LegalAgentsPhasesPanel.tsx",
    (id) => (id === "../lib/legalAgentsPhasesApi" ? mockedPhasesApi : require(id)),
  );

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(
      React.createElement(LegalAgentsPhasesPanel, {
        initialTab: "filing",
        initialFilingPackageId: "fp-1",
      }),
    );
  });

  try {
    // Always human-required invariant banner
    const humanBanner = textContent(
      view.root.findByProps({ "data-testid": "filing-human-required-banner" }),
    );
    assert.match(humanBanner, /Always human-required — timeout never files/);

    // Candidate deadline is badged "Unconfirmed candidate deadline" before professional confirmation
    const deadlineBadgeBefore = textContent(
      view.root.findByProps({ "data-testid": "filing-deadline-badge" }),
    );
    assert.match(deadlineBadgeBefore, /Unconfirmed candidate deadline/);

    // Submit button is disabled until professional confirms forum, deadline, and fees
    const submitBtnBefore = view.root
      .findByProps({ "data-testid": "filing-submit-form" })
      .findAllByType("button")
      .find((b) => textContent(b).includes("Record human-required filing"));
    assert.equal(submitBtnBefore.props.disabled, true);

    // Professional checks confirmation checkbox and approves
    const approveForm = view.root.findByProps({ "data-testid": "filing-professional-approve-form" });
    const confirmCheckbox = approveForm
      .findAllByType("input")
      .find((i) => i.props.type === "checkbox");
    await TestRenderer.act(async () =>
      confirmCheckbox.props.onChange({ target: { checked: true } }),
    );
    await TestRenderer.act(async () => approveForm.props.onSubmit({ preventDefault() {} }));

    assert.equal(calls[0][0], "profApprove");
    assert.equal(calls[0][1].confirm_forum_deadline_fees, true);

    const deadlineBadgeAfter = textContent(
      view.root.findByProps({ "data-testid": "filing-deadline-badge" }),
    );
    assert.match(deadlineBadgeAfter, /Confirmed deadline/);

    // Submit human-required filing with idempotent action_identity
    const submitForm = view.root.findByProps({ "data-testid": "filing-submit-form" });
    await TestRenderer.act(async () => submitForm.props.onSubmit({ preventDefault() {} }));
    assert.equal(calls[1][0], "submit");
    assert.equal(calls[1][1].action_mode, "human_required");
    assert.equal(calls[1][1].caller_is_legal_agent, false);
    assert.ok(calls[1][1].action_identity.length > 0);

    // Reconcile the uncertain submission fsub-1
    const recForm = view.root.findByProps({ "data-testid": "reconcile-form-fsub-1" });
    await TestRenderer.act(async () => recForm.props.onSubmit({ preventDefault() {} }));
    assert.equal(calls[2][0], "reconcile");
    assert.equal(calls[2][1], "fsub-1");
    assert.equal(calls[2][2].reconciled_status, "confirmed");
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

// ============================================================================
// 4. LegalAgentsPanel View Toggle Integration
// ============================================================================

test("LegalAgentsPanel toggles cleanly between Agents and work orders and Work plans and phases", async () => {
  const realLegalAgentsApi = loadSource("../src/lib/legalAgentsApi.ts", (id) =>
    id === "./api" ? dummyApi : require(id),
  );
  const { LegalAgentsPanel } = loadSource("../src/components/LegalAgentsPanel.tsx", (id) => {
    if (id === "../lib/legalAgentsApi") {
      return {
        ...realLegalAgentsApi,
        listLegalAgents: async () => [],
        listWorkOrders: async () => [],
      };
    }
    if (id === "./LegalAgentsPhasesPanel") {
      return {
        LegalAgentsPhasesPanel: ({ firmId, profileId, matterId }) =>
          React.createElement("div", {
            "data-testid": "mounted-phases-panel",
            "data-firm-id": firmId ?? "",
            "data-profile-id": profileId ?? "",
            "data-matter-id": matterId ?? "",
          }),
      };
    }
    return require(id);
  });

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(
      React.createElement(LegalAgentsPanel, {
        firmId: "f1",
        profileId: "p1",
        matterId: "m-1",
      }),
    );
  });

  try {
    // Default view shows Agents & Work Orders, not Phases panel
    assert.equal(
      view.root.findByProps({ "data-testid": "legal-view-toggle-agents" }).props["aria-pressed"],
      true,
    );
    assert.equal(view.root.findAllByProps({ "data-testid": "mounted-phases-panel" }).length, 0);

    // Switch to Work Plans & Phases (M9/M10)
    await TestRenderer.act(async () => {
      view.root.findByProps({ "data-testid": "legal-view-toggle-phases" }).props.onClick();
    });
    const phasesNode = view.root.findByProps({ "data-testid": "mounted-phases-panel" });
    assert.equal(phasesNode.props["data-firm-id"], "f1");
    assert.equal(phasesNode.props["data-profile-id"], "p1");
    assert.equal(phasesNode.props["data-matter-id"], "m-1");
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

// ============================================================================
// 5. Preview Mock Router Coverage for M9/M10 Routes
// ============================================================================

test("wave2MockRouter handles all M9/M10 and Work Plan preview routes with safety invariants", async () => {
  const { createWave2MockHandler } = loadSource("../src/preview/wave2MockRouter.ts");
  const handle = createWave2MockHandler();

  // Work Plans
  const plansRes = await handle("/v1/legal-work-plans?matter_id=m-1", { method: "GET" });
  assert.equal(plansRes.status, 200);
  const plans = await plansRes.json();
  assert.ok(plans.length >= 1);
  assert.equal(plans[0].cost_label, "firm_internal_cost");
  assert.equal(plans[0].is_client_price, false);

  const estRes = await handle(`/v1/legal-work-plans/${plans[0].id}/billing-estimate`, {
    method: "GET",
  });
  assert.equal(estRes.status, 200);
  const est = await estRes.json();
  assert.equal(est.cost_label, "firm_internal_cost");
  assert.equal(est.is_client_price, false);

  // Bulk Review blocks conclusion until all docs read
  const bulkRes = await handle("/v1/legal-bulk-reviews/br-preview-1", { method: "GET" });
  assert.equal(bulkRes.status, 200);
  const bulk = await bulkRes.json();
  assert.equal(bulk.conclusion_allowed, false);

  const blockedConclude = await handle("/v1/legal-bulk-reviews/br-preview-1/conclude", {
    method: "POST",
    body: JSON.stringify({ conclusion: "Premature" }),
  });
  assert.equal(blockedConclude.status, 409);

  // Web Research returns untrusted_web_finding and supports verify
  const webRes = await handle("/v1/legal-web-research/findings", { method: "GET" });
  assert.equal(webRes.status, 200);
  const findings = await webRes.json();
  assert.ok(findings.length >= 1);
  assert.equal(findings[0].provenance_class, "untrusted_web_finding");
  assert.equal(findings[0].is_official_authority, false);

  // Negotiation blocks legal_agent dispatch and enforces dual approval
  const blockedDispatch = await handle("/v1/negotiations/positions/neg-pos-preview-1/dispatch", {
    method: "POST",
    body: JSON.stringify({ actor_type: "legal_agent" }),
  });
  assert.equal(blockedDispatch.status, 403);

  const blockedDualDispatch = await handle("/v1/negotiations/positions/neg-pos-preview-1/dispatch", {
    method: "POST",
    body: JSON.stringify({ actor_type: "professional_human" }),
  });
  assert.equal(blockedDualDispatch.status, 403);

  // Filing starts unconfirmed_candidate, rejects non-human_required, and replays idempotent action_identity
  const filingRes = await handle("/v1/filings/packages/fp-preview-1", { method: "GET" });
  assert.equal(filingRes.status, 200);
  const fp = await filingRes.json();
  assert.equal(fp.deadline_status, "unconfirmed_candidate");

  const nonHumanFiling = await handle("/v1/filings/packages/fp-preview-1/submissions", {
    method: "POST",
    body: JSON.stringify({
      action_identity: "act-auto-1",
      submission_channel: "manual_with_receipt",
      action_mode: "automatic",
    }),
  });
  assert.equal(nonHumanFiling.status, 403);

  const approveFiling = await handle("/v1/filings/packages/fp-preview-1/professional-approve", {
    method: "POST",
    body: JSON.stringify({
      expected_package_hash: fp.package_hash,
      confirm_forum_deadline_fees: true,
    }),
  });
  assert.equal(approveFiling.status, 200);
  const approvedFp = await approveFiling.json();
  assert.equal(approvedFp.deadline_status, "confirmed");

  const sub1 = await handle("/v1/filings/packages/fp-preview-1/submissions", {
    method: "POST",
    body: JSON.stringify({
      action_identity: "idem-filing-key-1",
      submission_channel: "manual_with_receipt",
      action_mode: "human_required",
      receipt_reference: "RCPT-99",
    }),
  });
  assert.equal(sub1.status, 201);
  const sub1Json = await sub1.json();
  assert.equal(sub1Json.replayed, false);

  const sub2 = await handle("/v1/filings/packages/fp-preview-1/submissions", {
    method: "POST",
    body: JSON.stringify({
      action_identity: "idem-filing-key-1",
      submission_channel: "manual_with_receipt",
      action_mode: "human_required",
      receipt_reference: "RCPT-99",
    }),
  });
  assert.equal(sub2.status, 201);
  const sub2Json = await sub2.json();
  assert.equal(sub2Json.replayed, true);
  assert.equal(sub2Json.id, sub1Json.id);
});

// ============================================================================
// Pickers instead of IDs and cents
// ============================================================================

test("parseMajorAmountToMinor turns typed amounts into integer minor units and explains mistakes", () => {
  const { parseMajorAmountToMinor } = loadPhasesApi();
  assert.deepEqual(parseMajorAmountToMinor("", "USD"), { ok: true, minor: null });
  assert.deepEqual(parseMajorAmountToMinor("25", "USD"), { ok: true, minor: 2500 });
  assert.deepEqual(parseMajorAmountToMinor("25.5", "GBP"), { ok: true, minor: 2550 });
  assert.deepEqual(parseMajorAmountToMinor("£1,250.05", "GBP"), { ok: true, minor: 125005 });
  assert.deepEqual(parseMajorAmountToMinor("0.10", "USD"), { ok: true, minor: 10 });
  assert.deepEqual(parseMajorAmountToMinor("1200", "JPY"), { ok: true, minor: 1200 });
  assert.equal(parseMajorAmountToMinor("12.5", "JPY").ok, false);
  assert.match(parseMajorAmountToMinor("1.234", "USD").error, /2 decimal places/);
  assert.match(parseMajorAmountToMinor("-3", "USD").error, /zero or more/);
  assert.match(parseMajorAmountToMinor("ten", "USD").error, /such as 25/);
});

test("bulk review form picks the profile and matter by name and sends the budget in minor units", async () => {
  const realMod = loadPhasesApi();
  const created = [];
  const mockedPhasesApi = {
    ...realMod,
    listWorkPlans: async () => [],
    createBulkReview: async (body) => {
      created.push(body);
      return makeBulkReview({ id: "br-new" });
    },
  };
  const { LegalAgentsPhasesPanel } = loadSource(
    "../src/components/LegalAgentsPhasesPanel.tsx",
    (id) => (id === "../lib/legalAgentsPhasesApi" ? mockedPhasesApi : require(id)),
  );
  const profiles = [
    { id: "prof-1", agent_id: "a1", agent_type: "firm", display_name: "Housing Desk", jurisdictions: [],
      practice_areas: [], languages: [], publication_state: "published", verified: true, handle: "housing" },
  ];
  const matters = [
    { matter_id: "m".repeat(32), sources: ["consultation"], last_activity_at: null, jurisdiction: null,
      topic: "tenancy_deposit", shared_fact_keys: [] },
  ];

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(
      React.createElement(LegalAgentsPhasesPanel, { initialTab: "bulk_review", profiles, matters, workOrders: [] }),
    );
  });
  try {
    const openBtn = view.root
      .findAllByType("button")
      .find((b) => textContent(b).includes("New bulk review set"));
    await TestRenderer.act(async () => openBtn.props.onClick());
    const form = view.root.findByProps({ "data-testid": "create-bulk-review-form" });
    const formText = textContent(form);
    assert.doesNotMatch(formText, /in cents/);
    assert.match(formText, /Budget per stage \(USD\)/);

    const [profileSelect, matterSelect] = form.findAllByType("select");
    assert.match(textContent(profileSelect), /Housing Desk/);
    assert.match(textContent(matterSelect), /Consultation/);
    await TestRenderer.act(async () => profileSelect.props.onChange({ target: { value: "prof-1" } }));
    await TestRenderer.act(async () => matterSelect.props.onChange({ target: { value: "m".repeat(32) } }));

    const inputs = form.findAllByType("input");
    const title = inputs.find((i) => i.props.placeholder === "e.g. Tenancy correspondence & annex bundle");
    const budget = inputs.find((i) => i.props.inputMode === "decimal");
    await TestRenderer.act(async () => title.props.onChange({ target: { value: "Deposit bundle" } }));
    await TestRenderer.act(async () => budget.props.onChange({ target: { value: "1.234" } }));
    assert.match(textContent(form), /at most 2 decimal places/);
    assert.equal(budget.props["aria-invalid"], true);
    await TestRenderer.act(async () => budget.props.onChange({ target: { value: "25.50" } }));
    const docs = form.findByType("textarea");
    await TestRenderer.act(async () => docs.props.onChange({ target: { value: "doc-1\ndoc-2" } }));

    await TestRenderer.act(async () => form.props.onSubmit({ preventDefault() {} }));
    assert.equal(created.length, 1);
    assert.equal(created[0].profile_id, "prof-1");
    assert.equal(created[0].matter_id, "m".repeat(32));
    assert.deepEqual(created[0].document_ids, ["doc-1", "doc-2"]);
    assert.equal(created[0].stage_budget_minor, 2550);
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});
