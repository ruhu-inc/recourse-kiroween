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
// MatterInspector wiring tests (Research, Billing, Lawyers + ClientReferrals)
// ============================================================================

function inspectorResolver(id) {
  if (id.endsWith(".css")) return {};
  if (id === "./Disclosures") {
    return { ClientDisclosures: () => React.createElement("div", { "data-testid": "disclosures" }) };
  }
  if (id === "./LawyerWork") {
    return {
      LawyerWork: ({ matterId, jurisdictionConfirmed }) =>
        React.createElement("div", {
          "data-testid": "lawyer-work",
          "data-matter": matterId,
          "data-ready": String(jurisdictionConfirmed),
        }),
    };
  }
  if (id === "./MatterManage") {
    return { MatterManage: () => React.createElement("div", { "data-testid": "matter-manage" }) };
  }
  if (id === "./MatterDocuments") {
    return { MatterDocuments: () => React.createElement("div", { "data-testid": "matter-documents" }) };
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
  if (id === "./ClientBillingPanel") {
    return {
      ClientBillingPanel: ({ matterId }) =>
        React.createElement("div", {
          "data-testid": "client-billing-panel",
          "data-matter": matterId,
        }),
    };
  }
  if (id === "./ReferralsPanel") {
    return {
      ClientReferralsPanel: ({ matterId }) =>
        React.createElement("div", {
          "data-testid": "client-referrals-panel",
          "data-matter": matterId,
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
    matterId: "m-42",
    defaultJurisdiction: "UK",
    defaultTopic: "Tenancy deposit",
    facts: {
      confirmed: [],
      candidates: [],
      notice: null,
      error: null,
      onConfirm: async () => {},
      onReject: async () => {},
      onCorrect: async () => {},
    },
    docs: {
      documents: [],
      uploads: [],
      onChanged: () => {},
    },
    sharing: {
      version: 1,
      onSent: async () => {},
    },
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

test("MatterInspector mounts GroundedResearchPanel, ClientBillingPanel, and ClientReferralsPanel in their respective tabs", () => {
  // 1. Research tab
  let view;
  TestRenderer.act(() => {
    view = TestRenderer.create(
      React.createElement(MatterInspector, makeInspectorProps({ activeTab: "research" })),
    );
  });
  try {
    const tabLabels = view.root
      .findAllByProps({ role: "tab" })
      .map((t) => textContent(t.children));
    // Billing and Sharing are sections of Lawyers; Notices of Activity.
    assert.deepEqual(tabLabels.map((label) => label.replace(/\d+$/, "")), [
      "Facts",
      "Documents",
      "Lawyers",
      "Research",
      "Activity",
    ]);

    const researchPanel = view.root.findByProps({ "data-testid": "grounded-research-panel" });
    assert.equal(researchPanel.props["data-matter"], "m-42");
    assert.equal(researchPanel.props["data-jurisdiction"], "UK");
    assert.equal(researchPanel.props["data-topic"], "Tenancy deposit");
  } finally {
    TestRenderer.act(() => view.unmount());
  }

  // 2. Billing tab
  TestRenderer.act(() => {
    view = TestRenderer.create(
      React.createElement(MatterInspector, makeInspectorProps({ activeTab: "billing" })),
    );
  });
  try {
    const billingPanel = view.root.findByProps({ "data-testid": "client-billing-panel" });
    assert.equal(billingPanel.props["data-matter"], "m-42");
  } finally {
    TestRenderer.act(() => view.unmount());
  }

  // 3. Lawyers tab includes both LawyerWork and ClientReferralsPanel in a separated Referrals section
  TestRenderer.act(() => {
    view = TestRenderer.create(
      React.createElement(MatterInspector, makeInspectorProps({ activeTab: "lawyers" })),
    );
  });
  try {
    const lawyerWork = view.root.findByProps({ "data-testid": "lawyer-work" });
    assert.equal(lawyerWork.props["data-matter"], "m-42");
    assert.equal(lawyerWork.props["data-ready"], "true");

    const referralsSection = view.root.findByProps({ className: "inspector-subsection" });
    assert.equal(referralsSection.props["aria-label"], "Referrals");
    const referralsPanel = referralsSection.findByProps({ "data-testid": "client-referrals-panel" });
    assert.equal(referralsPanel.props["data-matter"], "m-42");
  } finally {
    TestRenderer.act(() => view.unmount());
  }
});

// ============================================================================
// ProfessionalConsole wiring tests (Legal Agents, Referrals, Billing tabs)
// ============================================================================

async function mountWiredConsole({ profiles = [], startTab = "inbox" } = {}) {
  const api = {
    myProfiles: async () => profiles,
    reviewInbox: async () => ({ reviews: [], private_drafts: [] }),
    humanConversations: async () => ({ conversations: [] }),
    professionalConversations: async () => ({ conversations: [] }),
  };

  const { ProfessionalConsole } = loadSource("../src/components/ProfessionalConsole.tsx", (id) => {
    if (id === "../lib/api") {
      return {
        api,
        REPLY_SCOPES: [{ id: "scheduling", label: "Scheduling" }],
        SUBSTANTIVE_UNAVAILABLE: "Advice unavailable.",
      };
    }
    if (id === "./Disclosures") return { ScreeningInbox: () => React.createElement("div", { "data-testid": "screening-inbox" }) };
    if (id === "./ConsultationInbox") return { ConsultationInbox: () => React.createElement("div", { "data-testid": "consultation-inbox" }) };
    if (id === "./ProfessionalBuilder") {
      return {
        ProfessionalBuilder: ({ show }) => React.createElement("div", { "data-testid": `builder-${show}` }),
      };
    }
    if (id === "./HumanConversation") return { HumanConversation: () => React.createElement("div", { "data-testid": "human-conversation" }) };
    if (id === "./ConnectionsPanel") return { ConnectionsPanel: () => React.createElement("div", { "data-testid": "connections-panel" }) };
    if (id === "./LegalAgentsPanel") {
      return {
        LegalAgentsPanel: ({ firmId, profileId }) =>
          React.createElement("div", {
            "data-testid": "legal-agents-panel",
            "data-firm-id": firmId ?? "",
            "data-profile-id": profileId ?? "",
          }),
      };
    }
    if (id === "./BillingConsolePanel") {
      return {
        BillingConsolePanel: ({ profiles: passedProfiles }) =>
          React.createElement("div", {
            "data-testid": "billing-console-panel",
            "data-profile-count": String(passedProfiles ? passedProfiles.length : 0),
          }),
      };
    }
    if (id === "./ReferralsPanel") {
      return {
        ProfessionalReferralsPanel: ({ profileId }) =>
          React.createElement("div", {
            "data-testid": "professional-referrals-panel",
            "data-profile-id": profileId ?? "",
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
  return view;
}

test("ProfessionalConsole exposes Legal Agents, Referrals, and Billing tabs alongside all existing tabs", async () => {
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
    {
      id: "p2",
      agent_id: "r2",
      organisation_id: "f1",
      agent_type: "lawyer",
      display_name: "Hale & Okafor Litigation Desk",
      jurisdictions: ["England & Wales"],
      practice_areas: ["Litigation"],
      languages: ["en"],
      publication_state: "published",
      verified: true,
    },
  ];

  const view = await mountWiredConsole({ profiles, startTab: "inbox" });
  try {
    const tabButtons = view.root.findAllByProps({ role: "tab" });
    assert.deepEqual(
      tabButtons.map((t) => t.props.id),
      [
        "tab-inbox",
        "tab-agent",
        "tab-legal_agents",
        "tab-conversations",
        "tab-connections",
        "tab-referrals",
        "tab-billing",
        "tab-team",
      ],
    );

    // Switch to Legal Agents
    await TestRenderer.act(async () => {
      view.root.findByProps({ id: "tab-legal_agents" }).props.onClick();
    });
    const legalAgentsNode = view.root.findByProps({ "data-testid": "legal-agents-panel" });
    assert.equal(legalAgentsNode.props["data-firm-id"], "f1");
    assert.equal(legalAgentsNode.props["data-profile-id"], "p1");

    // Switch to Billing
    await TestRenderer.act(async () => {
      view.root.findByProps({ id: "tab-billing" }).props.onClick();
    });
    const billingNode = view.root.findByProps({ "data-testid": "billing-console-panel" });
    assert.equal(billingNode.props["data-profile-count"], "2");

    // Switch to Referrals and verify profile selector updates profileId
    await TestRenderer.act(async () => {
      view.root.findByProps({ id: "tab-referrals" }).props.onClick();
    });
    assert.equal(
      view.root.findByProps({ "data-testid": "professional-referrals-panel" }).props["data-profile-id"],
      "p1",
    );

    const profileSelect = view.root.findByProps({ id: "console-referrals-profile" });
    await TestRenderer.act(async () => {
      profileSelect.props.onChange({ target: { value: "p2" } });
    });
    assert.equal(
      view.root.findByProps({ "data-testid": "professional-referrals-panel" }).props["data-profile-id"],
      "p2",
    );
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

// ============================================================================
// AppSidebar professional navigation tests
// ============================================================================

test("AppSidebar renders Legal Work, Referrals, and Billing nav items in professional mode", () => {
  const { AppSidebar } = loadSource("../src/components/AppSidebar.tsx");
  const openedTabs = [];
  let view;
  TestRenderer.act(() => {
    view = TestRenderer.create(
      React.createElement(AppSidebar, {
        matters: [],
        selectedId: null,
        view: "practice",
        role: "professional",
        practiceTab: "legal_agents",
        practice: { agents: 1, awaitingReview: 2 },
        agent: null,
        coverage: null,
        open: false,
        onClose: () => {},
        onNewChat: () => {},
        onOpenMatter: () => {},
        onOpenPractice: (tab) => openedTabs.push(tab),
        onOpenDirectory: () => {},
        onSwitchRole: () => {},
      }),
    );
  });

  try {
    const practiceNav = view.root.findByProps({ "aria-label": "Your practice" });
    const navButtons = practiceNav.findAllByType("button");
    const labels = navButtons.map((btn) =>
      textContent(btn.findByProps({ className: "nav-label" }).children),
    );
    assert.deepEqual(labels, [
      "Inbox",
      "Client Agents",
      "Legal Work",
      "Conversations",
      "Connections",
      "Referrals",
      "Billing",
      "Team",
    ]);

    const legalAgentsBtn = navButtons[2];
    assert.equal(legalAgentsBtn.props["aria-current"], "page");

    TestRenderer.act(() => {
      navButtons[2].props.onClick();
      navButtons[5].props.onClick();
      navButtons[6].props.onClick();
    });
    assert.deepEqual(openedTabs, ["legal_agents", "referrals", "billing"]);
  } finally {
    TestRenderer.act(() => view.unmount());
  }
});

// ============================================================================
// Preview mock fetch router tests (Wave 2 routes)
// ============================================================================

test("wave2MockRouter handles all Wave 2 preview endpoints cleanly", async () => {
  const { createWave2MockHandler } = loadSource("../src/preview/wave2MockRouter.ts");
  const handle = createWave2MockHandler();

  const jurRes = await handle("/v1/research/jurisdictions", { method: "GET" });
  assert.equal(jurRes.status, 200);
  const jurJson = await jurRes.json();
  assert.deepEqual(jurJson.jurisdictions, ["EU", "US-FED", "US-CA", "US-NY", "UK"]);
  assert.match(jurJson.non_binding_notice, /Preview/i);

  const searchRes = await handle("/v1/matters/m-1/research/grounded", {
    method: "POST",
    body: JSON.stringify({ query: "deposit £1,450 test@example.com", jurisdictions: ["UK"], include_web_grounding: true }),
  });
  assert.equal(searchRes.status, 200);
  const searchJson = await searchRes.json();
  assert.equal(searchJson.verified_official_corpus, false);
  assert.ok(searchJson.redactions.includes("currency_amount"));
  assert.ok(searchJson.redactions.includes("email"));
  assert.ok(searchJson.hits.length >= 2);

  const refRes = await handle("/v1/referrals?role=client", { method: "GET" });
  assert.equal(refRes.status, 200);
  const refJson = await refRes.json();
  assert.ok(refJson.client_referrals.length >= 1);

  const agentsRes = await handle("/v1/legal-agents", { method: "GET" });
  assert.equal(agentsRes.status, 200);
  const agentsJson = await agentsRes.json();
  assert.ok(agentsJson.length >= 2);

  const ordersRes = await handle("/v1/legal-work-orders", { method: "GET" });
  assert.equal(ordersRes.status, 200);
  const ordersJson = await ordersRes.json();
  assert.ok(ordersJson.length >= 1);

  const productRes = await handle("/v1/legal-work-products/wp-preview-1", { method: "GET" });
  assert.equal(productRes.status, 200);
  const productJson = await productRes.json();
  assert.equal(productJson.is_private, true);

  const settingsRes = await handle("/v1/billing/settings/r1", { method: "GET" });
  assert.equal(settingsRes.status, 200);
  const settingsJson = await settingsRes.json();
  assert.equal(settingsJson.agent_id, "r1");

  const quotesRes = await handle("/v1/quotes?matter_id=m-1", { method: "GET" });
  assert.equal(quotesRes.status, 200);
  const quotesJson = await quotesRes.json();
  assert.ok(quotesJson.quotes.length >= 1);

  const invoicesRes = await handle("/v1/invoices?matter_id=m-1", { method: "GET" });
  assert.equal(invoicesRes.status, 200);
  const invoicesJson = await invoicesRes.json();
  assert.ok(invoicesJson.invoices.length >= 1);
});
