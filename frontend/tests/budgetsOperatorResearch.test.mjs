import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);

class FakeApiError extends Error {
  constructor(status, message = "API error") {
    super(message);
    this.status = status;
  }
}

const SHA_A = "a".repeat(64);
const SHA_B = "b".repeat(64);
const ORG_ID = "11111111111111111111111111111111";
const USER_ID = "22222222222222222222222222222222";
const MATTER_ID = "33333333333333333333333333333333";

function loadBudgetsApi(reqStub = async () => ({})) {
  return loadSource("../src/lib/budgetsApi.ts", (id) =>
    id === "./api" ? { req: reqStub, ApiError: FakeApiError } : require(id),
  );
}

function loadUsageBudgetsPanel(reqStub) {
  const budgetsMod = loadBudgetsApi(reqStub);
  return loadSource("../src/components/UsageBudgetsPanel.tsx", (id) => {
    if (id === "../lib/budgetsApi") return budgetsMod;
    return require(id);
  });
}

function loadOperatorApi(reqStub = async () => ({})) {
  return loadSource("../src/lib/operatorApi.ts", (id) =>
    id === "./api" ? { req: reqStub, ApiError: FakeApiError } : require(id),
  );
}

function loadOperatorConsole(reqStub) {
  const operatorMod = loadOperatorApi(reqStub);
  const budgetsMod = loadBudgetsApi(reqStub);
  const tabsMod = loadSource("../src/components/Tabs.tsx");
  return loadSource("../src/components/OperatorConsole.tsx", (id) => {
    if (id === "../lib/operatorApi") return operatorMod;
    if (id === "../lib/budgetsApi") return budgetsMod;
    if (id === "./Tabs") return tabsMod;
    return require(id);
  });
}

function loadSourcedResearchApi(reqStub = async () => ({})) {
  return loadSource("../src/lib/sourcedResearchApi.ts", (id) =>
    id === "./api" ? { req: reqStub, ApiError: FakeApiError } : require(id),
  );
}

function loadSourcedResearchPanel(reqStub) {
  const researchMod = loadSourcedResearchApi(reqStub);
  return loadSource("../src/components/SourcedResearchPanel.tsx", (id) => {
    if (id === "../lib/sourcedResearchApi") return researchMod;
    return require(id);
  });
}

function nodeText(node) {
  if (node === null || node === undefined || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(nodeText).join(" ");
  if (node.children) return node.children.map(nodeText).join(" ");
  return "";
}

function renderText(renderer) {
  return nodeText(renderer.toJSON()).replace(/\s+/g, " ").trim();
}

function findButton(renderer, labelSubstring) {
  return renderer.root.findAllByType("button").find((btn) =>
    nodeText(btn).replace(/\s+/g, " ").includes(labelSubstring),
  );
}

async function flushMicrotasks(rounds = 4) {
  for (let i = 0; i < rounds; i += 1) {
    await Promise.resolve();
  }
}

/* ============================================================================
   1. Integer-Safe Budget Formatting & Parsing (No Float Drift)
   ============================================================================ */

test("formatUsdNanos and parseUsdToNanos preserve exact integer precision without float drift", () => {
  const {
    formatUsdNanos,
    nanosToUsdInput,
    parseUsdToNanos,
    formatTokenCount,
    formatMessageCount,
    formatCallCount,
    parseNonNegativeInt,
    computeUtilizationBreakdown,
  } = loadBudgetsApi();

  assert.equal(formatUsdNanos(0), "$0.00");
  assert.equal(formatUsdNanos(1), "$0.000000001");
  assert.equal(formatUsdNanos(1_500_000_000), "$1.50");
  // Classic IEEE-754 float trap: 19.99 * 1e9 or 0.1 + 0.2
  assert.equal(parseUsdToNanos("19.99"), 19_990_000_000);
  assert.equal(formatUsdNanos(19_990_000_000), "$19.99");
  assert.equal(parseUsdToNanos("0.000000001"), 1);
  assert.equal(parseUsdToNanos("$1,000.00"), 1_000_000_000_000);
  assert.equal(formatUsdNanos(1_000_000_000_000), "$1,000.00");
  assert.equal(nanosToUsdInput(19_990_000_000), "19.99");
  assert.equal(nanosToUsdInput(500_000), "0.0005");
  assert.equal(formatUsdNanos(-250_000_000), "-$0.25");

  // Reject negative, >9 decimals, scientific notation, overflow, garbage
  assert.equal(parseUsdToNanos("-1.00"), null);
  assert.equal(parseUsdToNanos("0.0000000001"), null);
  assert.equal(parseUsdToNanos("1e5"), null);
  assert.equal(parseUsdToNanos("1000.000000001"), null);
  assert.equal(parseUsdToNanos("abc"), null);

  assert.equal(formatTokenCount(0), "0 tokens");
  assert.equal(formatTokenCount(1), "1 token");
  assert.equal(formatTokenCount(1250000), "1,250,000 tokens");
  assert.equal(formatMessageCount(1), "1 message");
  assert.equal(formatMessageCount(4200), "4,200 messages");
  assert.equal(formatCallCount(1), "1 call");
  assert.equal(formatCallCount(250), "250 calls");

  assert.equal(parseNonNegativeInt("1,250,000", 10_000_000), 1_250_000);
  assert.equal(parseNonNegativeInt("-5", 100), null);
  assert.equal(parseNonNegativeInt("12.5", 100), null);
  assert.equal(parseNonNegativeInt("101", 100), null);

  const okBar = computeUtilizationBreakdown(250, 100, 1000);
  assert.equal(okBar.usedPct, 25);
  assert.equal(okBar.reservedPct, 10);
  assert.equal(okBar.totalPct, 35);
  assert.equal(okBar.tone, "ok");

  const warnBar = computeUtilizationBreakdown(750, 50, 1000);
  assert.equal(warnBar.tone, "warn");

  const exhaustedBar = computeUtilizationBreakdown(900, 200, 1000);
  assert.equal(exhaustedBar.totalPct, 100);
  assert.equal(exhaustedBar.tone, "exhausted");
});

/* ============================================================================
   2. Budgets API Contracts & UsageBudgetsPanel Component
   ============================================================================ */

test("budgetsApi routes personal and organisation model/message budgets accurately", async () => {
  const calls = [];
  const api = loadBudgetsApi(async (method, path, body) => {
    calls.push({ method, path, body });
    return {};
  });

  await api.getPersonalModelBudget();
  await api.updatePersonalModelBudget({
    client_operation_id: "op-1",
    expected_revision: 0,
    max_tokens: 50000,
    max_cost_usd_nanos: 5_000_000_000,
    max_model_calls: 25,
  });
  await api.listPersonalModelBudgetVersions({ after_revision: 3, limit: 10 });

  await api.getOrganisationModelBudget(ORG_ID);
  await api.updateOrganisationModelBudget(ORG_ID, {
    client_operation_id: "op-2",
    expected_revision: 2,
    max_tokens: 200000,
    max_cost_usd_nanos: 20_000_000_000,
  });
  await api.listOrganisationModelBudgetVersions(ORG_ID, { limit: 20 });

  await api.getPersonalMessageBudget();
  await api.updatePersonalMessageBudget({
    client_operation_id: "op-3",
    expected_revision: 1,
    max_messages: 40,
  });
  await api.listPersonalMessageBudgetVersions({ after_revision: 1, limit: 5 });

  await api.getOrganisationMessageBudget(ORG_ID);
  await api.updateOrganisationMessageBudget(ORG_ID, {
    client_operation_id: "op-4",
    expected_revision: 0,
    max_messages: 200,
  });
  await api.listOrganisationMessageBudgetVersions(ORG_ID);

  assert.deepEqual(
    calls.map((c) => `${c.method} ${c.path}`),
    [
      "GET /v1/model-budget",
      "PUT /v1/model-budget",
      "GET /v1/model-budget/versions?after_revision=3&limit=10",
      `GET /v1/organisations/${ORG_ID}/model-budget`,
      `PUT /v1/organisations/${ORG_ID}/model-budget`,
      `GET /v1/organisations/${ORG_ID}/model-budget/versions?limit=20`,
      "GET /v1/message-budget",
      "PUT /v1/message-budget",
      "GET /v1/message-budget/versions?after_revision=1&limit=5",
      `GET /v1/organisations/${ORG_ID}/message-budget`,
      `PUT /v1/organisations/${ORG_ID}/message-budget`,
      `GET /v1/organisations/${ORG_ID}/message-budget/versions`,
    ],
  );
  assert.equal(calls[1].body.client_operation_id, "op-1");
  assert.equal(calls[1].body.expected_revision, 0);
  assert.equal(calls[7].body.max_messages, 40);
});

test("UsageBudgetsPanel renders utilization bars, submits optimistic revision edits, and displays history", async () => {
  const requests = [];
  const modelView = {
    scope_key: `organisation:${ORG_ID}`,
    revision: 2,
    policy: {
      id: "mpv-2",
      schema: "owner-model-budget-v2",
      scope_key: `organisation:${ORG_ID}`,
      revision: 2,
      actor_user_id: USER_ID,
      client_operation_id: "seed-op-2",
      max_tokens: 500000,
      max_cost_usd_nanos: 25_000_000_000,
      max_model_calls: 100,
      daily_timezone: "UTC",
      grants_execution: false,
      created_at: "2026-11-20T10:00:00+00:00",
      policy_hash: SHA_A,
      authority_hash: SHA_B,
    },
    platform_ceiling: {
      max_tokens: 1_000_000,
      max_cost_usd_nanos: 100_000_000_000,
      max_model_calls: 500,
    },
    today: {
      period_start: "2026-11-21",
      resets_at: "2026-11-22T00:00:00+00:00",
      max_tokens: 500000,
      max_cost_usd_nanos: 25_000_000_000,
      max_model_calls: 100,
      model_calls_admitted: 12,
      model_calls_available: 88,
      tokens_used: 120000,
      tokens_reserved: 30000,
      cost_accounted_usd_nanos: 4_500_000_000,
      cost_reserved_usd_nanos: 1_000_000_000,
      tokens_available: 350000,
      cost_available_usd_nanos: 19_500_000_000,
    },
    cost_basis: "approved upper rates; not an invoice",
    model_call_basis: "admission attempts, including uncertain/no-execution calls",
    grants_execution: false,
  };

  const messageView = {
    scope_key: `organisation:${ORG_ID}`,
    revision: 1,
    policy: {
      id: "msgv-1",
      schema: "sender-message-policy-v1",
      scope_key: `organisation:${ORG_ID}`,
      revision: 1,
      actor_user_id: USER_ID,
      client_operation_id: "msg-seed-1",
      max_messages: 50,
      daily_timezone: "UTC",
      grants_execution: false,
      snapshot_hash: SHA_B,
      created_at: "2026-11-20T11:00:00+00:00",
    },
    platform_ceiling: 200,
    today: {
      period_start: "2026-11-21",
      max_messages: 50,
      messages_admitted: 8,
      messages_available: 42,
    },
    enforcement_started_at: "2026-11-01T00:00:00+00:00",
    accounting_state: "current",
    coverage: "recorded sender admissions; pre-enforcement ownership is not inferred",
    grants_execution: false,
  };

  const reqStub = async (method, path, body) => {
    requests.push({ method, path, body });
    if (method === "GET" && path === `/v1/organisations/${ORG_ID}/model-budget`) {
      return modelView;
    }
    if (method === "GET" && path.startsWith(`/v1/organisations/${ORG_ID}/model-budget/versions`)) {
      return { versions: [modelView.policy], next_after_revision: null };
    }
    if (method === "GET" && path === `/v1/organisations/${ORG_ID}/message-budget`) {
      return messageView;
    }
    if (method === "GET" && path.startsWith(`/v1/organisations/${ORG_ID}/message-budget/versions`)) {
      return { versions: [messageView.policy], next_after_revision: null };
    }
    if (method === "PUT" && path === `/v1/organisations/${ORG_ID}/model-budget`) {
      const updated = {
        ...modelView,
        revision: 3,
        policy: { ...modelView.policy, revision: 3, ...body },
      };
      return { saved_policy: updated.policy, current: updated };
    }
    throw new Error(`Unexpected request: ${method} ${path}`);
  };

  const { UsageBudgetsPanel } = loadUsageBudgetsPanel(reqStub);

  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(
      React.createElement(UsageBudgetsPanel, {
        scope: "organisation",
        organisationId: ORG_ID,
        canEdit: true,
      }),
    );
    await flushMicrotasks();
  });

  const text = renderText(renderer);
  assert.ok(text.includes("Organisation usage and budgets"));
  assert.ok(text.includes("Limits only cap usage"));
  assert.ok(text.includes("not an invoice"));
  assert.ok(text.includes("150,000 / 500,000 tokens"));
  assert.ok(text.includes("$5.50 / $25.00"));
  assert.ok(text.includes("8 / 50 messages"));
  assert.ok(text.includes("seed-op-2"));

  // Check progress bars exist
  const bars = renderer.root.findAll((el) => el.props?.role === "progressbar");
  assert.equal(bars.length, 4);

  // Submit updated model budget
  const forms = renderer.root.findAllByType("form");
  assert.equal(forms.length, 2);

  await act(async () => {
    forms[0].props.onSubmit({ preventDefault() {} });
    await flushMicrotasks();
  });

  const putCall = requests.find((r) => r.method === "PUT" && r.path.includes("/model-budget"));
  assert.ok(putCall, "Expected PUT model-budget call");
  assert.equal(putCall.body.expected_revision, 2);
  assert.equal(putCall.body.max_tokens, 500000);
  assert.equal(putCall.body.max_cost_usd_nanos, 25_000_000_000);
  assert.equal(putCall.body.max_model_calls, 100);
  assert.ok(typeof putCall.body.client_operation_id === "string" && putCall.body.client_operation_id.length > 0);

  await act(async () => {
    renderer.unmount();
  });
});

test("UsageBudgetsPanel hides edit forms when canEdit=false and warns on incomplete message accounting", async () => {
  const reqStub = async (_method, path) => {
    if (path === "/v1/model-budget") {
      return {
        scope_key: `user:${USER_ID}`,
        revision: 0,
        policy: null,
        platform_ceiling: {
          max_tokens: 100000,
          max_cost_usd_nanos: 10_000_000_000,
          max_model_calls: 50,
        },
        today: {
          period_start: "2026-11-21",
          resets_at: "2026-11-22T00:00:00+00:00",
          max_tokens: 100000,
          max_cost_usd_nanos: 10_000_000_000,
          max_model_calls: 50,
          model_calls_admitted: 0,
          model_calls_available: 50,
          tokens_used: 0,
          tokens_reserved: 0,
          cost_accounted_usd_nanos: 0,
          cost_reserved_usd_nanos: 0,
          tokens_available: 100000,
          cost_available_usd_nanos: 10_000_000_000,
        },
        cost_basis: "approved upper rates; not an invoice",
        model_call_basis: "admission attempts",
        grants_execution: false,
      };
    }
    if (path === "/v1/message-budget") {
      return {
        scope_key: `user:${USER_ID}`,
        revision: 0,
        policy: null,
        platform_ceiling: 100,
        today: {
          period_start: "2026-11-21",
          max_messages: 100,
          messages_admitted: 12,
          messages_available: null,
        },
        enforcement_started_at: "2026-11-01T00:00:00+00:00",
        accounting_state: "incomplete",
        coverage: "recorded sender admissions",
        grants_execution: false,
      };
    }
    return { versions: [], next_after_revision: null };
  };

  const { UsageBudgetsPanel } = loadUsageBudgetsPanel(reqStub);
  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(
      React.createElement(UsageBudgetsPanel, { scope: "personal", canEdit: false }),
    );
    await flushMicrotasks();
  });

  assert.equal(renderer.root.findAllByType("form").length, 0);
  const text = renderText(renderer);
  assert.ok(text.includes("Accounting incomplete"));
  assert.ok(text.includes("withheld"));

  await act(async () => {
    renderer.unmount();
  });
});

/* ============================================================================
   3. Operator API Contracts, Honest Capability Badges & OperatorConsole
   ============================================================================ */

test("classifyCapabilityState never claims configured or available capabilities are live", () => {
  const { classifyCapabilityState, redactPotentialPii } = loadOperatorApi();

  const cfg = classifyCapabilityState("configured", "not_verified");
  assert.equal(cfg.label, "Configured (unverified)");
  assert.equal(cfg.liveVerified, false);

  const avail = classifyCapabilityState("available", "not_verified");
  assert.equal(avail.label, "Available (unverified)");
  assert.equal(avail.liveVerified, false);

  assert.equal(classifyCapabilityState("gated").label, "Gated");
  assert.equal(classifyCapabilityState("blocked").label, "Blocked");
  assert.equal(classifyCapabilityState("not_built").label, "Not built");
  assert.equal(classifyCapabilityState("not_configured").label, "Not configured");

  assert.equal(
    redactPotentialPii("Contact alice@example.com or +44 20 7946 0958"),
    "Contact [redacted-email] or [redacted-number]",
  );
});

test("operatorApi covers all operator endpoints with exact backend routes and payloads", async () => {
  const calls = [];
  const { operatorApi } = loadOperatorApi(async (method, path, body) => {
    calls.push({ method, path, body });
    return {};
  });

  await operatorApi.getCapabilities();
  await operatorApi.decideVerification("ver-1", { approve: true, expires_at: "2027-06-01" });
  await operatorApi.suspendProfile("prof-1", "Bar license lapsed");
  await operatorApi.liftProfileSuspension("prof-1", "Renewed certificate verified");
  await operatorApi.listAdvisoryCategories("draft");
  await operatorApi.getAdvisoryCategory("cat-1");
  await operatorApi.createNoticeOptionsTemplateDraft();
  await operatorApi.recordCategoryApproval("cat-1", {
    kind: "pilot_entry",
    statement: "Reviewed",
    evidence_refs: ["ref-1"],
  });
  await operatorApi.transitionAdvisoryCategory("cat-1", {
    target: "suspended",
    reason: "Policy pause",
    roadmap_approval_record_ids: [],
  });
  await operatorApi.getAdviceAdmissionDecision("adm-1");
  await operatorApi.listPendingModelUsage({ limit: 25, after_id: "call-0" });
  await operatorApi.getModelUsageRecord("call-1");
  await operatorApi.resolveModelUsage("call-1", {
    expected_snapshot: SHA_A,
    outcome: "retain_ceiling",
    evidence_reference: "ticket-123",
    evidence_sha256: SHA_B,
  });
  await operatorApi.inspectModelAllocation("call-1");
  await operatorApi.previewAccountingRepair("call-1", ["platform", `user:${USER_ID}`]);
  await operatorApi.inspectUsageDispute("call-1");
  await operatorApi.suspendLegalAgentCapability("cap-1", {
    reason: "Safety halt",
    task_type: "legal_drafting",
  });

  assert.deepEqual(
    calls.map((c) => `${c.method} ${c.path}`),
    [
      "GET /v1/operator/capabilities",
      "POST /v1/verifications/ver-1/decide",
      "POST /v1/operator/profiles/prof-1/suspend",
      "POST /v1/operator/profiles/prof-1/lift",
      "GET /v1/operator/advisory-categories?state=draft",
      "GET /v1/operator/advisory-categories/cat-1",
      "POST /v1/operator/advisory-categories/templates/services_contract_notice_options_v1",
      "POST /v1/operator/advisory-categories/cat-1/approvals",
      "POST /v1/operator/advisory-categories/cat-1/transitions",
      "GET /v1/operator/advice-admissions/adm-1",
      "GET /v1/operator/model-usage?limit=25&after_id=call-0",
      "GET /v1/operator/model-usage/call-1",
      "POST /v1/operator/model-usage/call-1/resolve",
      "GET /v1/operator/model-usage/call-1/allocation",
      "POST /v1/operator/model-usage/call-1/repair-preview",
      "GET /v1/operator/model-usage/call-1/dispute",
      "POST /v1/operator/legal-agents/capabilities/cap-1/suspend",
    ],
  );
  assert.deepEqual(calls[16].body, {
    reason: "Safety halt",
    task_type: "legal_drafting",
  });
});

test("OperatorConsole renders honest capability badges and requires confirmation before suspending capability", async () => {
  const calls = [];
  const sampleCapabilities = {
    environment: "staging",
    gcp_region: "europe-west2",
    capabilities: {
      "auth.firebase": { state: "configured", live_access: "not_verified" },
      models: {
        provider: "vertex_ai",
        primary: {
          state: "configured",
          model_id: "vertex_ai/gemini-2.5-pro",
          live_access: "not_verified",
        },
        bulk: { state: "not_configured", detail: "no model ID configured" },
        fallback: { state: "configured", model_id: "bedrock/claude", live_access: "not_verified" },
        task_budget: {
          state: "configured",
          missing_rate_roles: [],
          counting: "exact provider count required",
          cost_accounting: "approved upper rates; not provider invoices",
          live_access: "not_verified",
        },
      },
      "worker.dispatch": { state: "configured", mode: "cloud_tasks", live_access: "not_verified" },
      "worker.oidc": { state: "configured", live_access: "not_verified" },
      database: { state: "configured", mode: "cloud_sql_iam", live_access: "not_verified" },
      "professional.substantive_responses": {
        state: "gated",
        detail: "Requires cleared screening and client disclosure consent",
      },
      documents: { state: "blocked", detail: "malware scanner not configured" },
      "notifications.in_app": { state: "available", live_access: "not_verified" },
      "notifications.email": { state: "not_built", detail: "no SES sender exists" },
      consultations: { state: "configured", live_access: "not_verified" },
    },
    limits: {
      step_budget_seconds: 120,
      worker_request_timeout_seconds: 300,
      lease_seconds: 90,
      dispatch_deadline_seconds: 600,
      model_daily: {
        period: "UTC admission day",
        platform: { max_tokens: 10_000_000, max_model_calls: 5000, max_cost_usd_nanos: 500_000_000_000 },
        user: { max_tokens: 200_000, max_model_calls: 100, max_cost_usd_nanos: 10_000_000_000 },
        organisation: { max_tokens: 1_000_000, max_model_calls: 500, max_cost_usd_nanos: 50_000_000_000 },
      },
      message_daily: {
        period: "UTC admission day",
        platform: 10000,
        user: 100,
        organisation: 500,
      },
    },
    note: "configured is not live: credentialed smoke tests are required",
  };

  const reqStub = async (method, path, body) => {
    calls.push({ method, path, body });
    if (method === "GET" && path === "/v1/operator/capabilities") return sampleCapabilities;
    if (method === "POST" && path === "/v1/operator/legal-agents/capabilities/cap-99/suspend") {
      return {
        capability_id: "cap-99",
        version_key: "platform-legal-v1",
        task_type: "legal_research",
        state: "suspended",
        suspended_at: "2026-11-21T10:00:00+00:00",
        suspended_by_subject: "op-sub",
        reason: body.reason,
        affected_instance_count: 14,
        paused_work_order_count: 3,
      };
    }
    return { categories: [], receipts: [] };
  };

  const { OperatorConsole } = loadOperatorConsole(reqStub);
  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(React.createElement(OperatorConsole));
    await flushMicrotasks();
  });

  const capText = renderText(renderer);
  assert.ok(capText.includes("Configured is not live"));
  assert.ok(capText.includes("Configured (unverified)"));
  assert.ok(capText.includes("Not built"));
  assert.ok(capText.includes("Gated"));
  assert.ok(capText.includes("Blocked"));

  // Switch to Legal agent capabilities tab
  const legalTabBtn = findButton(renderer, "Legal agent capabilities");
  assert.ok(legalTabBtn);
  await act(async () => {
    legalTabBtn.props.onClick();
    await flushMicrotasks();
  });

  // Fill capability ID, task type, and reason
  const inputs = renderer.root.findAllByType("input");
  const capInput = inputs.find((i) =>
    String(i.props.placeholder || "").includes("Opaque capability version ID"),
  );
  const taskSelect = renderer.root.findAllByType("select")[0];
  const reasonTextarea = renderer.root.findAllByType("textarea")[0];

  await act(async () => {
    capInput.props.onChange({ target: { value: "cap-99" } });
    taskSelect.props.onChange({ target: { value: "legal_research" } });
    reasonTextarea.props.onChange({ target: { value: "Emergency halt on citation drift" } });
  });

  // First submit opens confirmation prompt — MUST NOT post yet!
  const capForm = renderer.root.findAllByType("form")[0];
  await act(async () => {
    capForm.props.onSubmit({ preventDefault() {} });
    await flushMicrotasks();
  });

  assert.equal(
    calls.filter((c) => c.path.includes("/suspend")).length,
    0,
    "Destructive capability suspension must require confirmation before posting",
  );
  assert.ok(renderText(renderer).includes("Confirm global capability suspension"));

  // Clicking confirmation posts the exact request
  const confirmBtn = findButton(renderer, "Confirm capability suspension");
  assert.ok(confirmBtn);
  await act(async () => {
    confirmBtn.props.onClick();
    await flushMicrotasks();
  });

  const suspendCall = calls.find((c) => c.path.includes("/suspend"));
  assert.ok(suspendCall);
  assert.deepEqual(suspendCall.body, {
    reason: "Emergency halt on citation drift",
    task_type: "legal_research",
  });
  const afterText = renderText(renderer);
  assert.ok(afterText.includes("platform-legal-v1"));
  assert.ok(afterText.includes("14"));
  assert.ok(afterText.includes("3"));

  await act(async () => {
    renderer.unmount();
  });
});

test("OperatorConsole handles non-operator 404 gracefully without exposing operator controls", async () => {
  const { OperatorConsole } = loadOperatorConsole(async () => {
    throw new FakeApiError(404, "Not found");
  });
  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(React.createElement(OperatorConsole));
    await flushMicrotasks();
  });
  assert.ok(renderText(renderer).includes("Operator workspace unavailable"));
  await act(async () => {
    renderer.unmount();
  });
});

/* ============================================================================
   4. Official Sourced Legal Research & Assessments (P1.3)
   ============================================================================ */

test("sourcedResearchApi endpoints and outcome classification cover all backend routes", async () => {
  const calls = [];
  const mod = loadSourcedResearchApi(async (method, path, body) => {
    calls.push({ method, path, body });
    return {};
  });

  await mod.startSourcedResearch(MATTER_ID, {
    client_request_id: "req-1",
    question: "What statutory notice period applies?",
    current_law: true,
    as_of_omitted: false,
    explanation_language: "en",
  });
  await mod.getResearchPlan(MATTER_ID, "plan-1");
  await mod.recheckResearchPlan(MATTER_ID, "plan-1");
  await mod.listMatterAssessments(MATTER_ID);
  await mod.getMatterAssessment(MATTER_ID, "assess-1");
  await mod.recheckMatterAssessment(MATTER_ID, "assess-1");

  assert.deepEqual(
    calls.map((c) => `${c.method} ${c.path}`),
    [
      `POST /v1/matters/${MATTER_ID}/research`,
      `GET /v1/matters/${MATTER_ID}/research/plan-1`,
      `POST /v1/matters/${MATTER_ID}/research/plan-1/recheck`,
      `GET /v1/matters/${MATTER_ID}/assessments`,
      `GET /v1/matters/${MATTER_ID}/assessments/assess-1`,
      `POST /v1/matters/${MATTER_ID}/assessments/assess-1/recheck`,
    ],
  );

  assert.equal(mod.classifyAssessmentOutcome("answer").released, true);
  assert.equal(mod.classifyAssessmentOutcome("ready").released, true);
  assert.equal(mod.classifyAssessmentOutcome("lawyer_review").released, false);
  assert.equal(mod.classifyAssessmentOutcome("coverage_gap").released, false);
  assert.equal(mod.classifyAssessmentOutcome("evidence_gap").released, false);
  assert.equal(mod.classifyAssessmentOutcome("blocked").tone, "error");
});

test("SourcedResearchPanel distinguishes official corpus, launches research, inspects citations/limits, and rechecks", async () => {
  const calls = [];
  const answerSummary = {
    id: "rev-1",
    plan_id: "plan-1",
    matter_id: MATTER_ID,
    assessment_id: "la-1",
    revision: 1,
    run_number: 1,
    outcome: "answer",
    state: "released",
    content_hash: SHA_A,
    released_at: "2026-11-21T09:00:00+00:00",
    last_checked_at: "2026-11-21T09:00:00+00:00",
    stale: null,
    reply: {
      type: "legal_assessment_reply",
      schema: "research-reply-1",
      outcome: "answer",
      plan_id: "plan-1",
      assessment_id: "rev-1",
      message: "The answer below is limited to what the cited sources support.",
      is_legal_authority: true,
    },
  };

  const heldSummary = {
    id: "rev-2",
    plan_id: "plan-2",
    matter_id: MATTER_ID,
    assessment_id: "la-2",
    revision: 2,
    run_number: 1,
    outcome: "lawyer_review",
    state: "held",
    content_hash: SHA_B,
    released_at: null,
    last_checked_at: "2026-11-21T09:15:00+00:00",
    stale: null,
    reply: {
      type: "legal_assessment_reply",
      schema: "research-reply-1",
      outcome: "lawyer_review",
      plan_id: "plan-2",
      assessment_id: "rev-2",
      message: "Supported sources were found, but this question needs a lawyer's review.",
      is_legal_authority: false,
    },
  };

  const answerDetail = {
    ...answerSummary,
    assessment: { limits: ["Applies only to commercial services contracts in England & Wales."] },
    bindings: {},
    validation: { violation_codes: [] },
    reply: {
      ...answerSummary.reply,
      attribution: "automated_under_policy",
      summary: { text: "Reasonable notice is implied where no fixed notice period is agreed." },
      limits: ["Applies only to commercial services contracts in England & Wales."],
      findings: [
        {
          id: "f-1",
          issue_id: "issue-notice",
          claim_kind: "legal_rule",
          statement: "Under s.14 Supply of Goods and Services Act 1982, implied terms govern timing.",
          conditions: ["Commercial B2B services contract"],
          assumptions: [],
          legal_citations: [
            {
              anchor_id: "oa-anchor-1",
              source_id: "ukpga-1982-29",
              version_id: "v2026-01",
              quote: "where the time for the service to be carried out is not fixed by the contract",
              byte_start: 120,
              byte_end: 192,
              currentness: "current",
              binds: "binding",
              checked_at: "2026-11-21T09:00:00+00:00",
            },
          ],
          document_citations: [],
        },
      ],
      unanswered: [],
      questions: [],
    },
  };

  const heldDetail = {
    ...heldSummary,
    assessment: { limits: ["Requires review by a qualified solicitor."] },
    bindings: {},
    validation: { violation_codes: ["recommendation_requires_review"] },
    reply: {
      ...heldSummary.reply,
      findings: [],
      limits: ["Requires review by a qualified solicitor."],
      unanswered: [],
      questions: [],
    },
  };

  const reqStub = async (method, path, body) => {
    calls.push({ method, path, body });
    if (method === "GET" && path === `/v1/matters/${MATTER_ID}/assessments`) {
      return { items: [answerSummary, heldSummary] };
    }
    if (method === "GET" && path === `/v1/matters/${MATTER_ID}/assessments/rev-1`) {
      return answerDetail;
    }
    if (method === "GET" && path === `/v1/matters/${MATTER_ID}/assessments/rev-2`) {
      return heldDetail;
    }
    if (method === "POST" && path === `/v1/matters/${MATTER_ID}/assessments/rev-1/recheck`) {
      return {
        outcome: "evidence_gap",
        changed: true,
        wait_until: null,
        assessment: {
          ...answerDetail,
          outcome: "evidence_gap",
          reply: {
            ...answerDetail.reply,
            outcome: "evidence_gap",
            is_legal_authority: false,
            findings: [],
            message: "The evidence found has a newer version that must be reassessed.",
          },
        },
      };
    }
    if (method === "POST" && path === `/v1/matters/${MATTER_ID}/research`) {
      return {
        id: "plan-new",
        matter_id: MATTER_ID,
        state: "completed",
        stage: "done",
        outcome: "evidence_gap",
        outcome_reason: "no_published_text",
        pending_inputs: [],
        jurisdiction: "UK-EW",
        as_of: "2026-11-21",
        as_of_omitted: false,
        run_number: 1,
        wait_until: null,
        wait_code: null,
        budget: { max_queries: 6 },
        usage: { queries: 2 },
        deadline_at: null,
        gap_recheck: true,
        issues: [
          {
            id: "issue-1",
            state: "evidence_gap",
            completion_reason: "no_published_text",
            queries_used: 2,
            reformulations_used: 1,
            rejected_phrasings: 0,
          },
        ],
        run: null,
        assessment_id: null,
        reply: {
          type: "legal_assessment_reply",
          schema: "research-reply-1",
          outcome: "evidence_gap",
          plan_id: "plan-new",
          assessment_id: null,
          message: "No published searchable text yet for this scope.",
        },
        created: true,
        dispatch_state: "dispatched",
      };
    }
    if (method === "POST" && path === `/v1/matters/${MATTER_ID}/research/plan-new/recheck`) {
      return {
        id: "plan-new",
        matter_id: MATTER_ID,
        state: "completed",
        stage: "recheck",
        outcome: "evidence_gap",
        outcome_reason: "no_published_text",
        pending_inputs: [],
        jurisdiction: "UK-EW",
        as_of: "2026-11-21",
        as_of_omitted: false,
        run_number: 2,
        wait_until: null,
        wait_code: null,
        budget: { max_queries: 6 },
        usage: { queries: 2 },
        deadline_at: null,
        gap_recheck: true,
        issues: [],
        run: null,
        assessment_id: null,
        reply: null,
        created: true,
        dispatch_state: "dispatched",
      };
    }
    throw new Error(`Unexpected request: ${method} ${path}`);
  };

  const { SourcedResearchPanel } = loadSourcedResearchPanel(reqStub);

  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(
      React.createElement(SourcedResearchPanel, {
        matterId: MATTER_ID,
        defaultJurisdiction: "UK-EW",
        defaultTopic: "services_contract",
        pollIntervalMs: 0,
      }),
    );
    await flushMicrotasks();
  });

  const initialText = renderText(renderer);
  assert.ok(initialText.includes("Check the law"));
  assert.ok(initialText.includes("Official law"));
  assert.ok(initialText.includes("answers only from official law"));
  assert.ok(!/corpus|public-API|grounding/i.test(initialText), initialText.match(/.{40}(corpus|public-API|grounding).{40}/i)?.[0]);
  assert.ok(initialText.includes("UK-EW"));

  // Launch sourced research
  const textarea = renderer.root.findByType("textarea");
  await act(async () => {
    textarea.props.onChange({
      target: { value: "What notice period applies to terminating our services agreement?" },
    });
  });

  const form = renderer.root.findByType("form");
  await act(async () => {
    form.props.onSubmit({ preventDefault() {} });
    await flushMicrotasks();
  });

  const startCall = calls.find((c) => c.method === "POST" && c.path.endsWith("/research"));
  assert.ok(startCall);
  assert.equal(startCall.body.current_law, true);
  assert.ok(startCall.body.client_request_id.startsWith("sr-"));
  assert.ok(renderText(renderer).includes("Research plan"));
  assert.ok(renderText(renderer).includes("plan-new"));

  // Trigger plan recheck
  const planRecheckBtn = findButton(renderer, "Recheck plan");
  assert.ok(planRecheckBtn);
  await act(async () => {
    planRecheckBtn.props.onClick();
    await flushMicrotasks();
  });
  assert.ok(calls.some((c) => c.path.endsWith("/research/plan-new/recheck")));

  // Inspect released assessment rev-1 with verified corpus citations & limits
  const rev1Btn = findButton(renderer, "Version 1");
  assert.ok(rev1Btn);
  await act(async () => {
    rev1Btn.props.onClick();
    await flushMicrotasks();
  });
  const rev1Text = renderText(renderer);
  assert.ok(rev1Text.includes("ukpga-1982-29"));
  assert.ok(rev1Text.includes("Quoted from official law"));
  assert.ok(rev1Text.includes("Applies only to commercial services contracts in England & Wales."));

  // Trigger assessment currentness recheck -> outcome downgrades to evidence_gap
  const assessRecheckBtn = findButton(renderer, "Check the law is still current");
  assert.ok(assessRecheckBtn);
  await act(async () => {
    assessRecheckBtn.props.onClick();
    await flushMicrotasks();
  });
  const afterRecheckText = renderText(renderer);
  assert.ok(afterRecheckText.includes('updated the outcome to "evidence_gap"'));
  assert.ok(afterRecheckText.includes("Conclusions withheld"));

  // Inspect held lawyer_review assessment rev-2
  const rev2Btn = findButton(renderer, "Version 2");
  assert.ok(rev2Btn);
  await act(async () => {
    rev2Btn.props.onClick();
    await flushMicrotasks();
  });
  const rev2Text = renderText(renderer);
  assert.ok(rev2Text.includes("Held for lawyer review"));
  assert.ok(rev2Text.includes("Conclusions withheld (lawyer_review)"));
  assert.ok(rev2Text.includes("recommendation_requires_review"));

  await act(async () => {
    renderer.unmount();
  });
});

/* ============================================================================
   5. Additional Edge Cases: 409 Conflict, Profile Moderation Confirmation & CSS
   ============================================================================ */

test("UsageBudgetsPanel handles 409 revision conflict with an explicit reload action", async () => {
  const reqStub = async (method, path) => {
    if (method === "PUT" && path === "/v1/message-budget") {
      throw new FakeApiError(409, "message budget revision changed; inspect again");
    }
    if (path === "/v1/model-budget") {
      return {
        scope_key: `user:${USER_ID}`,
        revision: 1,
        policy: null,
        platform_ceiling: {
          max_tokens: 100000,
          max_cost_usd_nanos: 10_000_000_000,
          max_model_calls: 50,
        },
        today: {
          period_start: "2026-11-21",
          resets_at: "2026-11-22T00:00:00+00:00",
          max_tokens: 100000,
          max_cost_usd_nanos: 10_000_000_000,
          max_model_calls: 50,
          model_calls_admitted: 0,
          model_calls_available: 50,
          tokens_used: 0,
          tokens_reserved: 0,
          cost_accounted_usd_nanos: 0,
          cost_reserved_usd_nanos: 0,
          tokens_available: 100000,
          cost_available_usd_nanos: 10_000_000_000,
        },
        cost_basis: "approved upper rates; not an invoice",
        model_call_basis: "admission attempts",
        grants_execution: false,
      };
    }
    if (path === "/v1/message-budget") {
      return {
        scope_key: `user:${USER_ID}`,
        revision: 4,
        policy: null,
        platform_ceiling: 100,
        today: {
          period_start: "2026-11-21",
          max_messages: 50,
          messages_admitted: 2,
          messages_available: 48,
        },
        enforcement_started_at: null,
        accounting_state: "not_started",
        coverage: "recorded sender admissions",
        grants_execution: false,
      };
    }
    return { versions: [], next_after_revision: null };
  };

  const { UsageBudgetsPanel } = loadUsageBudgetsPanel(reqStub);
  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(React.createElement(UsageBudgetsPanel, { scope: "personal" }));
    await flushMicrotasks();
  });

  const forms = renderer.root.findAllByType("form");
  await act(async () => {
    forms[1].props.onSubmit({ preventDefault() {} });
    await flushMicrotasks();
  });

  const text = renderText(renderer);
  assert.ok(text.includes("message budget revision changed"));
  assert.ok(text.includes("Reload latest revision"));

  await act(async () => {
    renderer.unmount();
  });
});

test("OperatorConsole requires confirmation before suspending a profile and displays zero raw PII", async () => {
  const calls = [];
  const reqStub = async (method, path, body) => {
    // The Verifications tab lists pending checks on open (manual test O1).
    if (method === "GET" && path === "/v1/verifications/pending") return [];
    calls.push({ method, path, body });
    if (method === "POST" && path === "/v1/operator/profiles/prof-42/suspend") {
      return {
        id: "prof-42",
        agent_id: "agent-42",
        agent_type: "lawyer",
        display_name: "Private Lawyer Name Should Not Render",
        jurisdictions: ["UK-EW"],
        practice_areas: ["contract"],
        languages: ["en"],
        publication_state: "suspended",
        verified: true,
        suspended_at: "2026-11-21T10:30:00+00:00",
        suspension_reason: "Escalated by alice@example.com for license check",
      };
    }
    return {};
  };

  const { OperatorConsole } = loadOperatorConsole(reqStub);
  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(
      React.createElement(OperatorConsole, { initialTab: "verifications" }),
    );
    await flushMicrotasks();
  });

  const profInput = renderer.root
    .findAllByType("input")
    .find((el) => String(el.props.placeholder || "").includes("Opaque profile ID"));
  const reasonArea = renderer.root.findAllByType("textarea")[0];

  await act(async () => {
    profInput.props.onChange({ target: { value: "prof-42" } });
    reasonArea.props.onChange({
      target: { value: "Escalated by alice@example.com for license check" },
    });
  });

  const forms = renderer.root.findAllByType("form");
  await act(async () => {
    forms[1].props.onSubmit({ preventDefault() {} });
    await flushMicrotasks();
  });

  assert.equal(calls.length, 0, "Profile suspension must require explicit confirmation");
  assert.ok(renderText(renderer).includes("Confirm profile suspension"));

  const confirmBtn = findButton(renderer, "Confirm profile suspension");
  assert.ok(confirmBtn);
  await act(async () => {
    confirmBtn.props.onClick();
    await flushMicrotasks();
  });

  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, "/v1/operator/profiles/prof-42/suspend");

  const finalText = renderText(renderer);
  assert.ok(finalText.includes("prof-42"));
  assert.ok(finalText.includes("suspended"));
  assert.ok(!finalText.includes("Private Lawyer Name Should Not Render"));
  assert.ok(!finalText.includes("alice@example.com"));
  assert.ok(finalText.includes("[redacted-email]"));

  await act(async () => {
    renderer.unmount();
  });
});

test("ux-budgets.css and ux-operator.css use only semantic Recourse tokens (no raw hex colors)", () => {
  for (const rel of ["../src/styles/ux-budgets.css", "../src/styles/ux-operator.css"]) {
    const css = readFileSync(new URL(rel, import.meta.url), "utf8");
    assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(css), false, `${rel} must not contain raw hex colors`);
    assert.equal(
      /var\(--(?:ink|blue|teal|green|amber|red|hue)-/.test(css),
      false,
      `${rel} must use semantic tokens, not primitive tokens`,
    );
  }
});

test("people see costs in whole cents, rounded, never as nanodollars", async () => {
  // On 2026-11-26 the usage page showed "$0.0650475".
  const { formatUsdCents } = loadBudgetsApi();
  assert.equal(formatUsdCents(65_047_500), "$0.07");
  assert.equal(formatUsdCents(9_934_952_500), "$9.93");
  assert.equal(formatUsdCents(10_000_000_000), "$10.00");
  assert.equal(formatUsdCents(0), "$0.00");
  assert.equal(formatUsdCents(3_000_000), "under $0.01");
  assert.equal(formatUsdCents(5_000_000), "$0.01");
});


test("OperatorConsole lists pending verifications with Approve and Reject, and leaves the operator's own firm alone", async () => {
  const calls = [];
  let pending = [
    { id: "ver-1", profile_id: "p1", display_name: "Adeyemi Tenancy Chambers", organisation_name: "Adeyemi Tenancy Chambers",
      check_type: "bar_membership", evidence_reference: "NBA/2020/123", jurisdictions: ["Lagos"],
      submitted_at: "2026-12-02T10:00:00+00:00", own: false },
    { id: "ver-2", profile_id: "p2", display_name: "My Own Practice", organisation_name: null,
      check_type: "bar_membership", evidence_reference: "x", jurisdictions: [], submitted_at: null, own: true },
  ];
  const reqStub = async (method, path, body) => {
    calls.push({ method, path, body });
    if (method === "GET" && path === "/v1/verifications/pending") return pending;
    if (method === "POST" && path === "/v1/verifications/ver-1/decide") {
      pending = pending.filter((row) => row.id !== "ver-1");
      return { id: "ver-1", profile_id: "p1", check_type: "bar_membership", state: "verified", reviewer: "op", expires_at: "2027-12-02" };
    }
    return {};
  };
  const { OperatorConsole } = loadOperatorConsole(reqStub);
  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(React.createElement(OperatorConsole, { initialTab: "verifications" }));
    await flushMicrotasks();
  });
  let text = renderText(renderer);
  assert.ok(text.includes("Adeyemi Tenancy Chambers"));
  assert.ok(text.includes("NBA/2020/123"));
  assert.ok(text.includes("Another operator decides this one"));
  const approves = renderer.root.findAllByType("button").filter((b) => b.children.join("") === "Approve");
  assert.equal(approves.length, 1, "the operator's own firm has no Approve button");
  await act(async () => {
    approves[0].props.onClick();
    await flushMicrotasks();
  });
  assert.ok(calls.some((c) => c.method === "POST" && c.path === "/v1/verifications/ver-1/decide" && c.body.approve === true));
  text = renderText(renderer);
  assert.ok(text.includes("is verified"));
  await act(async () => { renderer.unmount(); });
});
