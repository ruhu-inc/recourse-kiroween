import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { MessageContent } from "./load-message-content.mjs";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);

function textContent(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textContent).join("");
  return textContent(node.children);
}

// ============================================================================
// 1. MatterInspector Research Tab: Sourced + Grounded Research clearly separated
// ============================================================================

function inspectorResolver(id) {
  if (id.endsWith(".css")) return {};
  if (id === "./Disclosures") {
    return { ClientDisclosures: () => React.createElement("div", { "data-testid": "disclosures" }) };
  }
  if (id === "./LawyerWork") {
    return { LawyerWork: () => React.createElement("div", { "data-testid": "lawyer-work" }) };
  }
  if (id === "./MatterManage") {
    return { MatterManage: () => React.createElement("div", { "data-testid": "matter-manage" }) };
  }
  if (id === "./MatterDocuments") {
    return { MatterDocuments: () => React.createElement("div", { "data-testid": "matter-documents" }) };
  }
  if (id === "./ClientBillingPanel") {
    return { ClientBillingPanel: () => React.createElement("div", { "data-testid": "client-billing" }) };
  }
  if (id === "./ReferralsPanel") {
    return { ClientReferralsPanel: () => React.createElement("div", { "data-testid": "client-referrals" }) };
  }
  if (id === "./SourcedResearchPanel") {
    return {
      SourcedResearchPanel: ({ matterId, defaultJurisdiction, defaultTopic }) =>
        React.createElement("div", {
          "data-testid": "sourced-research-panel",
          "data-matter": matterId,
          "data-jurisdiction": defaultJurisdiction ?? "",
          "data-topic": defaultTopic ?? "",
        }),
    };
  }
  if (id === "./GroundedResearchPanel") {
    return {
      GroundedResearchPanel: ({ matterId, defaultJurisdiction, defaultTopic }) =>
        React.createElement("div", {
          "data-testid": "grounded-research-panel",
          "data-matter": matterId,
          "data-jurisdiction": defaultJurisdiction ?? "",
          "data-topic": defaultTopic ?? "",
        }),
    };
  }
  return require(id);
}

const { MatterInspector } = loadSource("../src/components/MatterInspector.tsx", inspectorResolver);

function makeInspectorProps(overrides = {}) {
  return {
    open: true,
    onClose: () => {},
    activeTab: "research",
    onTabChange: () => {},
    matterId: "m-99",
    defaultJurisdiction: "UK",
    defaultTopic: "Deposit protection",
    facts: {
      confirmed: [],
      candidates: [],
      notice: null,
      error: null,
      onConfirm: async () => {},
      onReject: async () => {},
      onCorrect: async () => {},
    },
    docs: { documents: [], uploads: [], onChanged: () => {} },
    sharing: { version: 1, onSent: async () => {} },
    notices: {
      notifications: [],
      unreadCount: 0,
      loading: false,
      error: null,
      onRefresh: () => {},
      onMarkRead: () => {},
      onOpenNotice: () => {},
    },
    timelineItems: [],
    lawyers: { jurisdictionConfirmed: true },
    ...overrides,
  };
}

test("MatterInspector Research tab separates answers from official law from other public sources, in plain words", () => {
  let view;
  TestRenderer.act(() => {
    view = TestRenderer.create(React.createElement(MatterInspector, makeInspectorProps()));
  });

  try {
    const sourcedSection = view.root.findByProps({
      "data-testid": "inspector-sourced-research-section",
    });
    const groundedSection = view.root.findByProps({
      "data-testid": "inspector-grounded-research-section",
    });

    assert.match(textContent(sourcedSection), /Answers from official law/);
    assert.match(textContent(groundedSection), /Other public sources/);
    // No internal terms (manual test I2).
    const all = textContent(view.root);
    assert.doesNotMatch(all, /corpus|grounding|public-API/i);

    const sourcedPanel = sourcedSection.findByProps({ "data-testid": "sourced-research-panel" });
    const groundedPanel = groundedSection.findByProps({ "data-testid": "grounded-research-panel" });
    assert.equal(sourcedPanel.props["data-matter"], "m-99");
    assert.equal(sourcedPanel.props["data-jurisdiction"], "UK");
    assert.equal(sourcedPanel.props["data-topic"], "Deposit protection");
    assert.equal(groundedPanel.props["data-matter"], "m-99");
    assert.equal(groundedPanel.props["data-jurisdiction"], "UK");
    assert.equal(groundedPanel.props["data-topic"], "Deposit protection");

    // Source view filter toggles between official corpus and public APIs & web
    const filterGroup = view.root.findByProps({ "aria-label": "Research source view" });
    const buttons = filterGroup.findAllByType("button");
    const officialBtn = buttons.find((b) => textContent(b) === "Official law");
    const groundedBtn = buttons.find((b) => textContent(b) === "Other public sources");
    assert.ok(officialBtn);
    assert.ok(groundedBtn);

    TestRenderer.act(() => officialBtn.props.onClick());
    assert.equal(
      view.root.findAllByProps({ "data-testid": "inspector-sourced-research-section" }).length,
      1,
    );
    assert.equal(
      view.root.findAllByProps({ "data-testid": "inspector-grounded-research-section" }).length,
      0,
    );

    TestRenderer.act(() => groundedBtn.props.onClick());
    assert.equal(
      view.root.findAllByProps({ "data-testid": "inspector-sourced-research-section" }).length,
      0,
    );
    assert.equal(
      view.root.findAllByProps({ "data-testid": "inspector-grounded-research-section" }).length,
      1,
    );
  } finally {
    TestRenderer.act(() => view.unmount());
  }
});

test("MatterInspector offers other public sources only where they cover the matter's place", () => {
  for (const place of ["Nigeria", "Lagos State, Nigeria", null]) {
    let view;
    TestRenderer.act(() => {
      view = TestRenderer.create(React.createElement(MatterInspector, makeInspectorProps({ defaultJurisdiction: place })));
    });
    try {
      assert.equal(view.root.findAllByProps({ "data-testid": "inspector-grounded-research-section" }).length, 0, place);
      assert.equal(view.root.findAllByProps({ "aria-label": "Research source view" }).length, 0, place);
      assert.equal(view.root.findAllByProps({ "data-testid": "inspector-sourced-research-section" }).length, 1, place);
    } finally {
      TestRenderer.act(() => view.unmount());
    }
  }
  const { publicSourceCodesFor } = loadSource("../src/lib/publicSources.ts");
  assert.deepEqual(publicSourceCodesFor("England"), ["UK"]);
  assert.deepEqual(publicSourceCodesFor("Los Angeles, California"), ["US-FED", "US-CA"]);
  assert.deepEqual(publicSourceCodesFor("France"), ["EU"]);
  assert.deepEqual(publicSourceCodesFor("Nigeria"), []);
});

// ============================================================================
// 2. Account menu: Usage and Budgets always there; Operator Console strictly gated
// ============================================================================

test("the account menu has Usage and Budgets, and the Operator Console ONLY when isOperator === true", () => {
  const { AppSidebar } = loadSource("../src/components/AppSidebar.tsx");
  const clicks = [];

  const baseSidebarProps = {
    matters: [],
    selectedId: null,
    view: "chat",
    role: "personal",
    practiceTab: "inbox",
    practice: { agents: 0, awaitingReview: 0 },
    coverage: null,
    open: false,
    onClose: () => {},
    onNewChat: () => {},
    onOpenMatter: () => {},
    onOpenPractice: () => {},
    onOpenDirectory: () => {},
    onOpenBudgets: () => clicks.push("budgets"),
    onOpenOperator: () => clicks.push("operator"),
    onSwitchRole: () => {},
  };
  const openMenu = (view) => {
    const row = view.root.findByProps({ className: "account-row" });
    TestRenderer.act(() => row.props.onClick());
    return view.root.findAll((n) => n.props.role === "menuitem" && n.type === "button");
  };

  // Non-operator (false & omitted): Usage and Budgets present, Operator Console absent
  for (const isOperatorValue of [false, undefined]) {
    let view;
    TestRenderer.act(() => {
      view = TestRenderer.create(
        React.createElement(AppSidebar, {
          ...baseSidebarProps,
          ...(isOperatorValue !== undefined ? { isOperator: isOperatorValue } : {}),
        }),
      );
    });
    try {
      const labels = openMenu(view).map((n) => textContent(n));
      assert.ok(labels.includes("Usage and Budgets"));
      assert.equal(labels.some((l) => l.includes("Operator Console")), false);
    } finally {
      TestRenderer.act(() => view.unmount());
    }
  }

  // Operator (isOperator === true): Operator Console shown and clickable
  let opView;
  TestRenderer.act(() => {
    opView = TestRenderer.create(
      React.createElement(AppSidebar, { ...baseSidebarProps, view: "operator", isOperator: true }),
    );
  });
  try {
    const budgetsBtn = openMenu(opView).find((b) => textContent(b).includes("Usage and Budgets"));
    assert.ok(budgetsBtn);
    TestRenderer.act(() => budgetsBtn.props.onClick());
    const operatorBtn = openMenu(opView).find((b) => textContent(b).includes("Operator Console"));
    assert.ok(operatorBtn);
    TestRenderer.act(() => operatorBtn.props.onClick());
    assert.deepEqual(clicks, ["budgets", "operator"]);
  } finally {
    TestRenderer.act(() => opView.unmount());
  }
});

// ============================================================================
// 3. App.tsx notification navigation routing (practice tabs + matter inspector tabs)
// ============================================================================

test("applyNotificationNavigation routes practice tabs and matter inspector tabs cleanly", () => {
  const { applyNotificationNavigation } = loadSource("../src/App.tsx", (id) => {
    if (id.endsWith(".css")) return {};
    if (id.startsWith("./components/")) {
      return new Proxy(
        {},
        {
          get: (_target, prop) =>
            prop === "useToast"
              ? () => () => {}
              : prop === "isNearBottom"
                ? () => true
                : prop === "matchWorkspaceShortcut"
                  ? () => null
                  : () => null,
        },
      );
    }
    return require(id);
  });

  const routed = [];
  const actions = {
    openMatter: (matterId, tab) => routed.push({ kind: "matter", matterId, tab }),
    openPractice: (tab) => routed.push({ kind: "practice", tab }),
  };

  // Practice-level consultation -> practice inbox
  applyNotificationNavigation(
    { objectType: "consultation", objectId: "ci1", matterId: null, taskId: null },
    actions,
  );
  // Practice-level referral -> practice referrals
  applyNotificationNavigation(
    { objectType: "referral", objectId: "ref-1", matterId: null, taskId: null },
    actions,
  );
  // Practice-level billing -> practice billing
  applyNotificationNavigation(
    { objectType: "billing", objectId: "inv-1", matterId: null, taskId: null },
    actions,
  );
  // Matter-scoped billing -> matter + billing inspector tab
  applyNotificationNavigation(
    { objectType: "quote", objectId: "q-1", matterId: "m-1", taskId: null },
    actions,
  );
  // Matter-scoped screening -> matter + sharing inspector tab
  applyNotificationNavigation(
    { objectType: "screening", objectId: "scr-1", matterId: "m-1", taskId: null },
    actions,
  );
  // General matter notice -> matter without forced tab
  applyNotificationNavigation(
    { objectType: "matter", objectId: "m-2", matterId: null, taskId: null },
    actions,
  );
  // Verification decided -> the practice's Agents page, where Publish is
  applyNotificationNavigation(
    { objectType: "verification", objectId: "v-1", matterId: null, taskId: null },
    actions,
  );

  assert.deepEqual(routed, [
    { kind: "practice", tab: "inbox" },
    { kind: "practice", tab: "referrals" },
    { kind: "practice", tab: "billing" },
    { kind: "matter", matterId: "m-1", tab: "billing" },
    { kind: "matter", matterId: "m-1", tab: "sharing" },
    { kind: "matter", matterId: "m-2", tab: undefined },
    { kind: "practice", tab: "agent" },
  ]);
});

// ============================================================================
// 4. ProfessionalConsole: Held assessments, SharedDocReader, and Org UsageBudgets
// ============================================================================

async function mountWave4Console({
  heldItems = [],
  heldFail404 = false,
  firms = [],
  profiles = [],
  startTab = "inbox",
} = {}) {
  const reqCalls = [];
  let currentHeld = structuredClone(heldItems);

  const mockReq = async (method, path, body) => {
    reqCalls.push({ method, path, body });
    if (path === "/v1/reviews/held-assessments") {
      if (heldFail404) {
        const err = new Error("Not found");
        err.status = 404;
        throw err;
      }
      return { items: currentHeld };
    }
    if (path === "/v1/reviews/held-assessments/har-1" && method === "GET") {
      return {
        ...currentHeld[0],
        exact_reply_text: "Exact verified reply text for counsel review.",
        citations: [
          {
            finding_id: "f1",
            source_id: "ukpga/2004/34",
            anchor_id: "uk-ha2004-s214-4",
            snapshot_state: "active",
          },
        ],
        live_recheck: { valid: true, reasons: [] },
      };
    }
    if (path === "/v1/reviews/held-assessments/har-1/recheck" && method === "POST") {
      return { review_id: "har-1", state: "pending", valid: true, reasons: [] };
    }
    if (path === "/v1/reviews/held-assessments/har-1/approve" && method === "POST") {
      currentHeld = currentHeld.map((h) => (h.review_id === "har-1" ? { ...h, state: "approved" } : h));
      return { review_id: "har-1", state: "approved" };
    }
    if (path === "/v1/reviews/held-assessments/har-1/reject" && method === "POST") {
      currentHeld = currentHeld.map((h) => (h.review_id === "har-1" ? { ...h, state: "rejected" } : h));
      return { review_id: "har-1", state: "rejected" };
    }
    return {};
  };

  const api = {
    myProfiles: async () => profiles,
    firms: async () => ({ user_id: "u1", permissions: [], firms }),
    reviewInbox: async () => ({ reviews: [], private_drafts: [] }),
    humanConversations: async () => ({ conversations: [] }),
    professionalConversations: async () => ({ conversations: [] }),
  };

  const { ProfessionalConsole } = loadSource("../src/components/ProfessionalConsole.tsx", (id) => {
    if (id === "../lib/api") {
      return {
        api,
        req: mockReq,
        REPLY_SCOPES: [{ id: "scheduling", label: "Scheduling" }],
        SUBSTANTIVE_UNAVAILABLE: "Advice unavailable.",
      };
    }
    if (id === "./Disclosures") return { ScreeningInbox: () => null };
    if (id === "./ConsultationInbox") return { ConsultationInbox: () => null };
    if (id === "./ProfessionalBuilder") {
      return { ProfessionalBuilder: ({ show }) => React.createElement("div", { "data-testid": `builder-${show}` }) };
    }
    if (id === "./HumanConversation") return { HumanConversation: () => null };
    if (id === "./ConnectionsPanel") return { ConnectionsPanel: () => null };
    if (id === "./LegalAgentsPanel") return { LegalAgentsPanel: () => null };
    if (id === "./BillingConsolePanel") return { BillingConsolePanel: () => null };
    if (id === "./ReferralsPanel") return { ProfessionalReferralsPanel: () => null };
    if (id === "./SharedDocReader") {
      return {
        SharedDocReader: ({ recipientAgentId }) =>
          React.createElement("div", {
            "data-testid": "shared-doc-reader-stub",
            "data-recipient-agent": recipientAgentId,
          }),
      };
    }
    if (id === "./UsageBudgetsPanel") {
      return {
        UsageBudgetsPanel: ({ scope, organisationId, canEdit }) =>
          React.createElement("div", {
            "data-testid": "org-budgets-panel-stub",
            "data-scope": scope,
            "data-org": organisationId ?? "",
            "data-can-edit": String(canEdit),
          }),
      };
    }
    if (id === "./MessageContent") return { MessageContent };
    return require(id);
  });

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(React.createElement(ProfessionalConsole, { startTab }));
  });
  return { view, reqCalls };
}

test("ProfessionalConsole Held Assessments stays quiet on 404 and supports Recheck, Approve, Reject, SharedDocReader, and Org UsageBudgets", async () => {
  // 1. Graceful 404 -> stays quiet
  const quiet = await mountWave4Console({ heldFail404: true });
  try {
    assert.equal(
      quiet.view.root.findAllByProps({ "data-testid": "held-assessments-section" }).length,
      0,
    );
    assert.equal(quiet.view.root.findAllByProps({ role: "alert" }).length, 0);
  } finally {
    await TestRenderer.act(async () => quiet.view.unmount());
  }

  // 2. Populated held assessment + SharedDocReader + Org UsageBudgets in Team tab
  const sampleHeld = {
    review_id: "har-1",
    state: "pending",
    matter_id: "m-1",
    assessment_revision_id: "asr-1",
    assessment_revision: 2,
    assessment_hash: "a".repeat(64),
    exact_reply_hash: "b".repeat(64),
  };
  const profiles = [
    {
      id: "p1",
      agent_id: "r1",
      organisation_id: "f1",
      agent_type: "firm",
      display_name: "Hale & Okafor Housing Desk",
      jurisdictions: ["England & Wales"],
      practice_areas: ["Housing"],
      languages: ["en"],
      publication_state: "published",
      verified: true,
    },
  ];
  const firms = [
    { id: "f1", name: "Hale & Okafor LLP", permissions: ["edit", "publish", "review", "manage_budget"] },
  ];

  const { view, reqCalls } = await mountWave4Console({
    heldItems: [sampleHeld],
    profiles,
    firms,
    startTab: "inbox",
  });

  try {
    const heldSection = view.root.findByProps({ "data-testid": "held-assessments-section" });
    assert.match(textContent(heldSection), /Held Assessments/);
    // The inbox opens on the first view with something waiting, with its count.
    const heldView = view.root
      .findAllByProps({ className: "ux-inbox-view" })
      .find((b) => textContent(b).includes("Held Assessments"));
    assert.equal(heldView.props["aria-current"], "true");
    assert.match(textContent(heldView), /Held Assessments1, 1 awaiting your review/);

    const findBtn = (label) =>
      heldSection.findAllByType("button").find((b) => textContent(b).trim() === label);

    // Approval is not offered until the lawyer has opened the exact reply.
    assert.equal(findBtn("Approve assessment"), undefined);
    await TestRenderer.act(async () => findBtn("Read the assessment").props.onClick());
    assert.match(textContent(heldSection), /Exact verified reply text for counsel review/);

    // Recheck calls POST /v1/reviews/held-assessments/har-1/recheck
    await TestRenderer.act(async () => findBtn("Recheck").props.onClick());
    assert.ok(
      reqCalls.some(
        (c) => c.method === "POST" && c.path === "/v1/reviews/held-assessments/har-1/recheck",
      ),
    );

    // Approve sends exact expected_revision, expected_assessment_hash, expected_reply_text
    await TestRenderer.act(async () => findBtn("Approve assessment").props.onClick());
    const approveCall = reqCalls.find(
      (c) => c.method === "POST" && c.path === "/v1/reviews/held-assessments/har-1/approve",
    );
    assert.ok(approveCall);
    assert.deepEqual(approveCall.body, {
      expected_revision: 2,
      expected_assessment_hash: "a".repeat(64),
      expected_reply_text: "Exact verified reply text for counsel review.",
    });

    // No shared-document reader is offered when nothing was shared (manual test K8);
    // conversations offer it only when the person shares a document.
    assert.equal(view.root.findAllByProps({ "data-testid": "toggle-inbox-shared-docs" }).length, 0);
    assert.equal(view.root.findAllByProps({ "data-testid": "shared-doc-reader-stub" }).length, 0);

    // Team tab mounts UsageBudgetsPanel scope="organisation"
    await TestRenderer.act(async () => {
      view.root.findByProps({ id: "tab-team" }).props.onClick();
    });
    const orgBudgets = view.root.findByProps({ "data-testid": "org-budgets-panel-stub" });
    assert.equal(orgBudgets.props["data-scope"], "organisation");
    assert.equal(orgBudgets.props["data-org"], "f1");
    assert.equal(orgBudgets.props["data-can-edit"], "true");
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }

  // 3. Reject held assessment flow
  const rej = await mountWave4Console({ heldItems: [sampleHeld], profiles, firms });
  try {
    const heldSection = rej.view.root.findByProps({ "data-testid": "held-assessments-section" });
    const rejectOpenBtn = heldSection
      .findAllByType("button")
      .find((b) => textContent(b).trim() === "Reject assessment");
    await TestRenderer.act(async () => rejectOpenBtn.props.onClick());
    const reasonInput = heldSection.findByProps({ id: "reject-reason-har-1" });
    await TestRenderer.act(async () =>
      reasonInput.props.onChange({ target: { value: "Citation needs counsel update" } }),
    );
    const confirmRejectBtn = heldSection
      .findAllByType("button")
      .find((b) => textContent(b).trim() === "Confirm rejection");
    await TestRenderer.act(async () => confirmRejectBtn.props.onClick());
    const rejectCall = rej.reqCalls.find(
      (c) => c.method === "POST" && c.path === "/v1/reviews/held-assessments/har-1/reject",
    );
    assert.ok(rejectCall);
    assert.deepEqual(rejectCall.body, { reason: "Citation needs counsel update" });
  } finally {
    await TestRenderer.act(async () => rej.view.unmount());
  }
});

// ============================================================================
// 5. Preview mock router serves ALL Wave 4 endpoints + is_operator fixture
// ============================================================================

test("wave2MockRouter serves all Wave 4 endpoints cleanly with zero errors", async () => {
  const { createWave2MockHandler } = loadSource("../src/preview/wave2MockRouter.ts");
  const handle = createWave2MockHandler();

  // Budgets (personal + organisation)
  const personalModel = await handle("/v1/model-budget", { method: "GET" });
  assert.equal(personalModel.status, 200);
  const pmJson = await personalModel.json();
  assert.equal(pmJson.grants_execution, false);
  assert.equal(pmJson.revision, 1);

  const personalModelVers = await handle("/v1/model-budget/versions?limit=25", { method: "GET" });
  assert.equal(personalModelVers.status, 200);
  assert.ok((await personalModelVers.json()).versions.length >= 1);

  const putPersonalModel = await handle("/v1/model-budget", {
    method: "PUT",
    body: JSON.stringify({
      client_operation_id: "op-test-1",
      expected_revision: 1,
      max_tokens: 400000,
      max_cost_usd_nanos: 5000000000,
      max_model_calls: 200,
    }),
  });
  assert.equal(putPersonalModel.status, 200);
  assert.equal((await putPersonalModel.json()).current.revision, 2);

  const conflictPut = await handle("/v1/model-budget", {
    method: "PUT",
    body: JSON.stringify({
      client_operation_id: "op-stale",
      expected_revision: 1,
      max_tokens: 300000,
      max_cost_usd_nanos: 4000000000,
    }),
  });
  assert.equal(conflictPut.status, 409);

  const personalMsg = await handle("/v1/message-budget", { method: "GET" });
  assert.equal(personalMsg.status, 200);
  const personalMsgVers = await handle("/v1/message-budget/versions", { method: "GET" });
  assert.equal(personalMsgVers.status, 200);

  const orgModel = await handle("/v1/organisations/f1/model-budget", { method: "GET" });
  assert.equal(orgModel.status, 200);
  const orgModelVers = await handle("/v1/organisations/f1/model-budget/versions", { method: "GET" });
  assert.equal(orgModelVers.status, 200);
  const orgMsg = await handle("/v1/organisations/f1/message-budget", { method: "GET" });
  assert.equal(orgMsg.status, 200);
  const orgMsgVers = await handle("/v1/organisations/f1/message-budget/versions", { method: "GET" });
  assert.equal(orgMsgVers.status, 200);

  // Sourced Official-Corpus Research & Assessments
  const startResearch = await handle("/v1/matters/m-1/research", {
    method: "POST",
    body: JSON.stringify({ client_request_id: "sr-1", question: "Deposit protection rules?" }),
  });
  assert.equal(startResearch.status, 201);
  const startedPlan = await startResearch.json();
  assert.ok(startedPlan.id);

  const getPlan = await handle(`/v1/matters/m-1/research/${startedPlan.id}`, { method: "GET" });
  assert.equal(getPlan.status, 200);

  const listAssessments = await handle("/v1/matters/m-1/assessments", { method: "GET" });
  assert.equal(listAssessments.status, 200);
  const assessmentsJson = await listAssessments.json();
  assert.ok(assessmentsJson.items.length >= 2);

  const getAssessment = await handle("/v1/matters/m-1/assessments/asr-preview-1", { method: "GET" });
  assert.equal(getAssessment.status, 200);

  const recheckAssessment = await handle("/v1/matters/m-1/assessments/asr-preview-1/recheck", {
    method: "POST",
  });
  assert.equal(recheckAssessment.status, 200);

  // Held assessments review inbox
  const listHeld = await handle("/v1/reviews/held-assessments", { method: "GET" });
  assert.equal(listHeld.status, 200);
  assert.ok((await listHeld.json()).items.length >= 1);

  const detailHeld = await handle("/v1/reviews/held-assessments/har-preview-1", { method: "GET" });
  assert.equal(detailHeld.status, 200);
  const heldDetailJson = await detailHeld.json();
  assert.equal(heldDetailJson.live_recheck.valid, true);

  const recheckHeld = await handle("/v1/reviews/held-assessments/har-preview-1/recheck", {
    method: "POST",
  });
  assert.equal(recheckHeld.status, 200);

  const approveHeld = await handle("/v1/reviews/held-assessments/har-preview-1/approve", {
    method: "POST",
    body: JSON.stringify({
      expected_revision: heldDetailJson.assessment_revision,
      expected_assessment_hash: heldDetailJson.assessment_hash,
      expected_reply_text: heldDetailJson.exact_reply_text,
    }),
  });
  assert.equal(approveHeld.status, 200);
  assert.equal((await approveHeld.json()).state, "approved");

  // Held requests, mandates, shared doc reader, billing capabilities
  const heldReqs = await handle("/v1/inquiries/m-1/held-requests", { method: "GET" });
  assert.equal(heldReqs.status, 200);
  assert.ok((await heldReqs.json()).held_requests.length >= 1);

  const mandates = await handle("/v1/inquiries/m-1/mandates", { method: "GET" });
  assert.equal(mandates.status, 200);
  assert.ok((await mandates.json()).mandates.length >= 1);

  const sharedDoc = await handle("/v1/recipients/r1/shared-documents/read", {
    method: "POST",
    body: JSON.stringify({
      matter_id: "m-1",
      purpose: "document_review",
      package_hash: "a".repeat(64),
      package_revision: 1,
      version_id: "v1",
    }),
  });
  assert.equal(sharedDoc.status, 200);
  assert.equal((await sharedDoc.json()).kind, "file");

  const billingCaps = await handle("/v1/billing/capabilities", { method: "GET" });
  assert.equal(billingCaps.status, 200);
  const capsJson = await billingCaps.json();
  assert.equal(capsJson.live_charging_enabled, false);
  assert.equal(capsJson.agent_money_actions_allowed, false);

  // Operator endpoints + aliases
  for (const opPath of [
    "/v1/operator/capabilities",
    "/v1/capabilities",
    "/v1/operator/advisory-categories",
    "/v1/advisory/categories",
    "/v1/operator/model-usage",
    "/v1/model-usage",
    "/v1/operator/model-usage/call-preview-1",
  ]) {
    const res = await handle(opPath, { method: "GET" });
    assert.equal(res.status, 200, `Expected 200 for ${opPath}`);
  }
});

test("preview fixtures enable is_operator: true for visual audit of Operator Console", async () => {
  const { api } = loadSource("../src/lib/api.ts");
  const { installFixtures } = loadSource("../src/preview/fixtures.ts", (id) => {
    if (id === "../lib/api") return { api };
    if (id === "./wave2MockRouter") return { installWave2PreviewRouter: () => {} };
    return require(id);
  });
  installFixtures();
  const acc = await api.account();
  assert.equal(acc.is_operator, true);
});
