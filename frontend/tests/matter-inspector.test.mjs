import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);

// Stub CSS imports and network-backed child panels where needed so component
// tests run deterministically in Node without a browser or live backend.
function inspectorResolver(id) {
  if (id.endsWith(".css")) return {};
  if (id === "./Disclosures") {
    return {
      ClientDisclosures: ({ matter, version }) =>
        React.createElement(
          "div",
          { "data-testid": "client-disclosures", "data-matter": matter, "data-version": version },
          "Disclosures stub",
        ),
    };
  }
  if (id === "./LawyerWork") {
    return {
      LawyerWork: ({ matterId, jurisdictionConfirmed }) =>
        React.createElement("div", {
          "data-testid": "lawyer-work", "data-matter": matterId, "data-ready": String(jurisdictionConfirmed),
        }, "Lawyer work stub"),
    };
  }
  if (id === "./GroundedResearchPanel") {
    return {
      GroundedResearchPanel: ({ matterId, defaultJurisdiction, defaultTopic }) =>
        React.createElement("div", {
          "data-testid": "grounded-research",
          "data-matter": matterId,
          "data-jurisdiction": defaultJurisdiction ?? "",
          "data-topic": defaultTopic ?? "",
        }, "Grounded research stub"),
    };
  }
  if (id === "./ClientBillingPanel") {
    return {
      ClientBillingPanel: ({ matterId }) =>
        React.createElement("div", {
          "data-testid": "client-billing",
          "data-matter": matterId,
        }, "Client billing stub"),
    };
  }
  if (id === "./ReferralsPanel") {
    return {
      ClientReferralsPanel: ({ matterId }) =>
        React.createElement("div", {
          "data-testid": "client-referrals",
          "data-matter": matterId,
        }, "Client referrals stub"),
    };
  }
  if (id === "./MatterDocuments") {
    return {
      MatterDocuments: ({ matterId, documents, uploads }) =>
        React.createElement(
          "div",
          {
            "data-testid": "matter-documents",
            "data-matter": matterId,
            "data-doc-count": documents.length + uploads.length,
          },
          "Documents stub",
        ),
    };
  }
  return require(id);
}

const {
  MatterInspector,
  classifyActivityItem,
  filterActivityItems,
  isNearBottom,
  matchWorkspaceShortcut,
} = loadSource("../src/components/MatterInspector.tsx", inspectorResolver);

const sampleFact = (id, key, value, extra = {}) => ({
  id,
  key,
  value,
  version: 1,
  controlled_key: true,
  source_quote: null,
  ...extra,
});

const sampleItems = [
  { kind: "user", text: "My landlord kept my deposit.", at: "2026-11-19T09:00:00Z" },
  { kind: "agent", text: "Let's confirm the tenancy end date.", at: "2026-11-19T09:01:00Z" },
  { kind: "consent", text: "You approved sharing 3 facts with Northbridge Law.", at: "2026-11-19T09:05:00Z" },
  { kind: "system", text: "Conflict check held pending screening clearance.", at: "2026-11-19T09:06:00Z" },
  { kind: "review", text: "Reviewed by supervising solicitor.", reviewer: "A. Patel", at: "2026-11-19T09:07:00Z" },
  {
    kind: "peer",
    text: "We can assist with tenancy deposit disputes.",
    sender: "Northbridge Intake Agent",
    ownerDisplayName: "Northbridge Law LLP",
    agentType: "professional",
    provenance: "human_reviewed",
    at: "2026-11-19T09:10:00Z",
  },
  {
    kind: "system",
    text: "Waiting for firm response from Harbor Legal.",
    actor: { name: "Harbor Legal", kind: "agent", presence: "waiting" },
    at: "2026-11-19T09:12:00Z",
  },
];

const sampleNotice = {
  id: "n-1",
  type: "disclosure_ready",
  typeLabel: "Disclosure ready",
  statusText: "Conflict check cleared for Northbridge Law.",
  createdAt: "2026-11-19T09:15:00Z",
  isUnread: true,
  matterId: "m-1",
  targetTab: null,
};

function baseProps(overrides = {}) {
  return {
    open: true,
    onClose: () => {},
    activeTab: "facts",
    onTabChange: () => {},
    matterId: "m-1",
    facts: {
      confirmed: [sampleFact("f1", "jurisdiction", "England and Wales")],
      candidates: [sampleFact("f2", "tenancy_end_date", "31 August", { source_quote: "ended 31 August" })],
      notice: null,
      error: null,
      onConfirm: async () => {},
      onReject: async () => {},
      onCorrect: async () => {},
    },
    docs: {
      documents: [{ id: "d-1", current_version_id: "v-1", versions: [] }],
      uploads: [{ key: "u-1", name: "lease.pdf", type: "application/pdf" }],
      onChanged: () => {},
    },
    sharing: {
      version: 2,
      onSent: async () => {},
    },
    notices: {
      notifications: [sampleNotice],
      unreadCount: 1,
      loading: false,
      error: null,
      onRefresh: () => {},
      onMarkRead: () => {},
      onOpenNotice: () => {},
    },
    timelineItems: sampleItems,
    ...overrides,
  };
}

function renderInspector(overrides = {}) {
  let view;
  TestRenderer.act(() => {
    view = TestRenderer.create(React.createElement(MatterInspector, baseProps(overrides)));
  });
  return view;
}

test("MatterInspector renders nothing when closed and five tabs with needs-you badges when open", () => {
  const closed = renderInspector({ open: false });
  try {
    assert.equal(closed.toJSON(), null);
  } finally {
    TestRenderer.act(() => closed.unmount());
  }

  const open = renderInspector({ open: true, activeTab: "facts" });
  try {
    const aside = open.root.findByProps({ id: "matter-inspector" });
    assert.equal(aside.props["aria-label"], "Matter inspector");
    const tabs = open.root.findAllByProps({ role: "tab" });
    assert.deepEqual(
      tabs.map((t) => t.props.id),
      [
        "inspector-tab-facts",
        "inspector-tab-docs",
        "inspector-tab-lawyers",
        "inspector-tab-research",
        "inspector-tab-activity",
      ],
      "five tabs on one row",
    );
    assert.deepEqual(tabs.map((t) => t.children.find((c) => c?.type === "span")?.children.join("")),
      ["Facts", "Documents", "Lawyers", "Research", "Activity"]);
    const badges = open.root.findAllByProps({ className: "inspector-tab-badge" });
    assert.deepEqual(
      badges.map((b) => b.children.join("")),
      ["1", "1"],
      "only what needs you: a detail to confirm (Facts) and an unread notice (Activity); no count on Documents",
    );
  } finally {
    TestRenderer.act(() => open.unmount());
  }
});

test("MatterInspector opens each section, lands Billing, Sharing and Notices inside their tabs, and moves with arrow keys", () => {
  const switched = [];
  const view = renderInspector({
    activeTab: "facts",
    onTabChange: (tab) => switched.push(tab),
  });
  try {
    // Facts tab wraps FactsPanel
    assert.ok(view.root.findByProps({ id: "matter-facts" }));
    const factsTab = view.root.findByProps({ id: "inspector-tab-facts" });
    TestRenderer.act(() => {
      factsTab.props.onKeyDown({ key: "ArrowRight", preventDefault: () => {} });
      factsTab.props.onKeyDown({ key: "ArrowLeft", preventDefault: () => {} });
    });
    assert.deepEqual(switched, ["docs", "activity"]);
  } finally {
    TestRenderer.act(() => view.unmount());
  }

  const docsView = renderInspector({ activeTab: "docs" });
  try {
    const docsNode = docsView.root.findByProps({ "data-testid": "matter-documents" });
    assert.equal(docsNode.props["data-matter"], "m-1");
    assert.equal(docsNode.props["data-doc-count"], 2);
  } finally {
    TestRenderer.act(() => docsView.unmount());
  }

  const sharingView = renderInspector({ activeTab: "sharing" });
  try {
    const sharingNode = sharingView.root.findByProps({ "data-testid": "client-disclosures" });
    assert.equal(sharingNode.props["data-matter"], "m-1");
    assert.equal(sharingNode.props["data-version"], 2);
  } finally {
    TestRenderer.act(() => sharingView.unmount());
  }

  const lawyersView = renderInspector({ activeTab: "lawyers", lawyers: { jurisdictionConfirmed: true } });
  try {
    const node = lawyersView.root.findByProps({ "data-testid": "lawyer-work" });
    assert.equal(node.props["data-matter"], "m-1");
    assert.equal(node.props["data-ready"], "true");
  } finally {
    TestRenderer.act(() => lawyersView.unmount());
  }

  // Billing and Sharing open inside Lawyers, with that section's filter pressed.
  const billingView = renderInspector({ activeTab: "billing" });
  try {
    assert.equal(billingView.root.findByProps({ id: "inspector-tab-lawyers" }).props["aria-selected"], true);
    assert.ok(billingView.root.findByProps({ "data-testid": "client-billing" }));
    const pressed = billingView.root.findAllByProps({ className: "inspector-filter-pill" })
      .filter((b) => b.props["aria-pressed"]).map((b) => b.children.join(""));
    assert.deepEqual(pressed, ["Billing"]);
  } finally {
    TestRenderer.act(() => billingView.unmount());
  }

  // Notices open inside Activity.
  const noticesView = renderInspector({ activeTab: "notices" });
  try {
    assert.equal(noticesView.root.findByProps({ id: "inspector-tab-activity" }).props["aria-selected"], true);
    const section = noticesView.root.findByProps({ "aria-label": "Notifications" });
    assert.ok(section);
  } finally {
    TestRenderer.act(() => noticesView.unmount());
  }

  const activityView = renderInspector({ activeTab: "activity" });
  try {
    const allItems = activityView.root.findAllByProps({ className: "inspector-activity-item" });
    assert.equal(allItems.length, sampleItems.length);

    const filterButtons = activityView.root.findAllByProps({ className: "inspector-filter-pill" });
    const securityBtn = filterButtons.find((b) => b.children.join("") === "Security");
    const firmsBtn = filterButtons.find((b) => b.children.join("") === "Firms");
    assert.ok(securityBtn);
    assert.ok(firmsBtn);

    TestRenderer.act(() => securityBtn.props.onClick());
    const securityItems = activityView.root.findAllByProps({ className: "inspector-activity-item" });
    assert.equal(securityItems.length, 3);

    TestRenderer.act(() => firmsBtn.props.onClick());
    const firmsItems = activityView.root.findAllByProps({ className: "inspector-activity-item" });
    assert.equal(firmsItems.length, 2);
  } finally {
    TestRenderer.act(() => activityView.unmount());
  }
});

test("classifyActivityItem and filterActivityItems separate All, Security, and Firms accurately", () => {
  assert.equal(classifyActivityItem(sampleItems[0]), "matter");
  assert.equal(classifyActivityItem(sampleItems[2]), "security");
  assert.equal(classifyActivityItem(sampleItems[3]), "security");
  assert.equal(classifyActivityItem(sampleItems[4]), "security");
  assert.equal(classifyActivityItem(sampleItems[5]), "firms");
  assert.equal(classifyActivityItem(sampleItems[6]), "firms");

  assert.equal(filterActivityItems(sampleItems, "all").length, 7);
  assert.equal(filterActivityItems(sampleItems, "security").length, 3);
  assert.equal(filterActivityItems(sampleItems, "firms").length, 2);
});

test("matchWorkspaceShortcut handles Cmd/Ctrl+. and Cmd/Ctrl+\\ and ignores editable inputs", () => {
  assert.equal(matchWorkspaceShortcut({ key: ".", metaKey: true }), "toggle-inspector");
  assert.equal(matchWorkspaceShortcut({ key: ".", ctrlKey: true }), "toggle-inspector");
  assert.equal(matchWorkspaceShortcut({ key: "\\", metaKey: true }), "toggle-sidebar");
  assert.equal(matchWorkspaceShortcut({ key: "\\", ctrlKey: true }), "toggle-sidebar");
  assert.equal(matchWorkspaceShortcut({ key: ".", metaKey: true, altKey: true }), null);
  assert.equal(matchWorkspaceShortcut({ key: "." }), null);
  assert.equal(
    matchWorkspaceShortcut({ key: ".", metaKey: true, target: { tagName: "TEXTAREA" } }),
    null,
  );
  assert.equal(
    matchWorkspaceShortcut({ key: "\\", ctrlKey: true, target: { tagName: "INPUT" } }),
    null,
  );
  assert.equal(
    matchWorkspaceShortcut({ key: ".", metaKey: true, target: { isContentEditable: true } }),
    null,
  );
});

test("isNearBottom detects when the user is near the bottom vs scrolled up", () => {
  assert.equal(isNearBottom(920, 400, 1400), true);
  assert.equal(isNearBottom(1000, 400, 1400), true);
  assert.equal(isNearBottom(500, 400, 1400), false);
});

test("ux-inspector.css uses only semantic tokens and supports mobile drawer and jump pill", () => {
  const css = readFileSync(new URL("../src/styles/ux-inspector.css", import.meta.url), "utf8");
  // No raw hex colors allowed — must use tokens from src/design/tokens.css
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(css), false);
  assert.match(css, /\.inspector-toggle\s*\{[^}]*display:\s*inline-flex/);
  assert.match(css, /\.new-activity-pill\s*\{/);
  assert.match(css, /@media\s*\(max-width:\s*860px\)/);
  assert.match(css, /\.matter-inspector\s*\{[^}]*position:\s*fixed/);
});

test("Chat settings holds export, memory and delete, and closes before a deleted chat is left", () => {
  const { ChatSettingsDialog } = loadSource("../src/components/ChatSettingsDialog.tsx", (id) =>
    id === "./MatterManage"
      ? { MatterManage: ({ matterId, matterTitle, onDeleted }) => React.createElement("button", {
          "data-testid": "matter-manage", "data-matter": matterId, "data-title": matterTitle, onClick: onDeleted,
        }, "Manage stub") }
      : require(id));
  const events = [];
  let view;
  TestRenderer.act(() => {
    view = TestRenderer.create(React.createElement(ChatSettingsDialog, {
      matterId: "m-1", title: "Deposit", agentName: "Ada",
      onClose: () => events.push("close"), onDeleted: () => events.push("deleted"),
    }));
  });
  const dialog = view.root.findByProps({ role: "dialog" });
  assert.equal(dialog.props["aria-modal"], "true");
  const manage = view.root.findByProps({ "data-testid": "matter-manage" });
  assert.equal(manage.props["data-title"], "Deposit");
  TestRenderer.act(() => manage.props.onClick());
  assert.deepEqual(events, ["close", "deleted"]);
  TestRenderer.act(() => dialog.props.onKeyDown({ key: "Escape", preventDefault() {} }));
  assert.deepEqual(events, ["close", "deleted", "close"]);
  view.unmount();
});
