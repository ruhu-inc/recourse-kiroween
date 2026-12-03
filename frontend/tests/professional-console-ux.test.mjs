import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { MessageContent } from "./load-message-content.mjs";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);

async function mountConsole({
  reviews = [],
  privateDrafts = [],
  humanConversations = [],
  conversations = [],
  profiles = [],
} = {}) {
  const sent = [];
  const screeningVersions = [];
  let currentReviews = [...reviews];

  const api = {
    myProfiles: async () => profiles,
    reviewInbox: async () => ({ reviews: currentReviews, private_drafts: privateDrafts }),
    humanConversations: async () => ({ conversations: humanConversations }),
    professionalConversations: async () => ({ conversations }),
    approveReview: async (...args) => {
      sent.push(["approve", ...args]);
      currentReviews = currentReviews.filter((r) => r.review_id !== args[0]);
    },
    rejectReview: async (...args) => {
      sent.push(["reject", ...args]);
      currentReviews = currentReviews.filter((r) => r.review_id !== args[0]);
    },
  };

  const { ProfessionalConsole } = loadSource("../src/components/ProfessionalConsole.tsx", (id) =>
    id === "../lib/api"
      ? {
          api,
          REPLY_SCOPES: [{ id: "scheduling", label: "Scheduling" }],
          SUBSTANTIVE_UNAVAILABLE: "Advice is unavailable until screening.",
        }
      : id === "./Disclosures"
        ? {
            ScreeningInbox: ({ version }) => {
              screeningVersions.push(version);
              return React.createElement("div", { "data-testid": "screening-inbox", "data-version": version });
            },
          }
        : id === "./ProfessionalBuilder"
          ? {
              ProfessionalBuilder: ({ show }) =>
                React.createElement("div", { "data-testid": `builder-${show}` }),
            }
          : id === "./HumanConversation"
            ? {
                HumanConversation: ({ threadId, reviewId }) =>
                  React.createElement("div", {
                    "data-testid": "human-conversation",
                    "data-thread": threadId ?? "",
                    "data-review": reviewId ?? "",
                  }),
              }
            : id === "./ConnectionsPanel"
              ? {
                  ConnectionsPanel: () => React.createElement("div", { "data-testid": "connections-panel" }),
                }
              : id === "./MessageContent"
                ? { MessageContent }
                : require(id),
  );

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(React.createElement(ProfessionalConsole));
  });
  return { view, sent, screeningVersions };
}

const viewButton = (view, label) =>
  view.root.findAllByProps({ className: "ux-inbox-view" }).find((b) => textContent(b).includes(label));
const inboxItem = (view, text) =>
  view.root.findAllByProps({ className: "ux-inbox-item" }).find((b) => textContent(b).includes(text));

function textContent(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textContent).join("");
  return textContent(node.children);
}

test("one inbox lists each queue as a view with its count and opens the first that has items", async () => {
  const { view, screeningVersions } = await mountConsole({
    reviews: [
      {
        review_id: "rev-ready",
        content_available: true,
        draft_content: "**Important:** see [guidance](https://example.org/guide) and [unsafe](javascript:alert(1)).",
        content_hash: "a".repeat(64),
        hold_reason: null,
      },
      {
        review_id: "rev-held",
        content_available: false,
        draft_content: "Stale hidden draft",
        content_hash: null,
        hold_reason: "Client access is paused.",
      },
    ],
    privateDrafts: [
      {
        review_id: "priv-1",
        reviewer_agent_id: "agent-1",
        draft_content: "**Internal note:** prepare checklist.",
        content_hash: "b".repeat(64),
      },
    ],
    humanConversations: [
      { thread_id: "th-human", review_id: null, agent_display_name: "Litigation Desk", updated_at: "2026-11-19T01:00:00Z" },
    ],
    conversations: [
      { thread_id: "th-agent", agent_display_name: "Intake Agent", updated_at: "2026-11-19T02:00:00Z" },
    ],
  });

  try {
    const rendered = textContent(view.toJSON());
    // Counts are visible and read out in words.
    assert.match(textContent(viewButton(view, "Needs Review")), /Needs Review2, 2 awaiting your review/);
    assert.match(textContent(viewButton(view, "Private Drafts")), /Private Drafts1, 1 draft$/);
    assert.match(textContent(viewButton(view, "Conversations")), /Conversations2, 2 conversations/);
    assert.equal(viewButton(view, "Needs Review").props["aria-current"], "true");
    assert.equal(viewButton(view, "Private Drafts").props["aria-current"], undefined);
    // Only the chosen queue is listed: drafts titled by the agent, never "Draft response 1".
    assert.match(rendered, /Ready to review/);
    assert.match(rendered, /Access held/);
    assert.match(rendered, /Client access is paused\./);
    assert.match(rendered, /Important: see guidance and unsafe\./);
    assert.doesNotMatch(rendered, /Draft response \d/);
    assert.doesNotMatch(rendered, /Internal note/);
    assert.match(rendered, /1 of 2/);
    assert.doesNotMatch(JSON.stringify(view.toJSON()), /Stale hidden draft/);
    assert.ok(screeningVersions.some((v) => v >= 1));

    // Draft is rendered via MessageContent (Markdown + sanitized links) and never editable inline.
    const strongNodes = view.root.findAllByType("strong");
    assert.ok(strongNodes.some((n) => textContent(n) === "Important:"));
    const links = view.root.findAllByType("a");
    assert.equal(links.length, 1);
    assert.equal(links[0].props.href, "https://example.org/guide");
    assert.equal(view.root.findAllByType("textarea").length, 0);
    assert.equal(view.root.findAllByType("input").length, 0);

    await TestRenderer.act(async () => viewButton(view, "Conversations").props.onClick());
    const conversationsText = textContent(view.toJSON());
    assert.match(conversationsText, /Human control/);
    assert.match(conversationsText, /Litigation Desk/);
    assert.match(conversationsText, /Intake Agent/);
    assert.doesNotMatch(conversationsText, /Ready to review/);
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("selecting private drafts, conversations, and mobile back navigation updates the detail pane", async () => {
  const { view } = await mountConsole({
    reviews: [
      {
        review_id: "rev-1",
        content_available: true,
        draft_content: "Ready response text.",
        content_hash: "a".repeat(64),
        hold_reason: null,
      },
    ],
    privateDrafts: [
      {
        review_id: "priv-1",
        reviewer_agent_id: "agent-1",
        draft_content: "**Private checklist** for counsel.",
        content_hash: "b".repeat(64),
      },
    ],
    humanConversations: [
      { thread_id: "th-human", review_id: null, agent_display_name: "Litigation Desk" },
    ],
  });

  try {
    const split = () => view.root.findByProps({ className: "ux-inbox-layout" });
    assert.equal(split().props["data-mobile-view"], "list");

    await TestRenderer.act(async () => viewButton(view, "Private Drafts").props.onClick());
    assert.equal(split().props["data-mobile-view"], "list");
    const privateItem = inboxItem(view, "Private checklist for counsel.");
    assert.match(textContent(privateItem), /^Your agent/);
    await TestRenderer.act(async () => privateItem.props.onClick());

    assert.equal(split().props["data-mobile-view"], "detail");
    assert.ok(view.root.findAllByType("strong").some((n) => textContent(n) === "Private checklist"));
    assert.equal(
      view.root.findAllByType("button").filter((b) => textContent(b) === "Approve & send").length,
      0,
    );

    const backButton = view.root
      .findAllByType("button")
      .find((b) => textContent(b) === "Back to inbox");
    await TestRenderer.act(async () => backButton.props.onClick());
    assert.equal(split().props["data-mobile-view"], "list");

    await TestRenderer.act(async () => viewButton(view, "Conversations").props.onClick());
    const convItem = inboxItem(view, "Litigation Desk");
    await TestRenderer.act(async () => convItem.props.onClick());

    assert.equal(split().props["data-mobile-view"], "detail");
    const convDetail = view.root.findByProps({ "data-testid": "human-conversation" });
    assert.equal(convDetail.props["data-thread"], "th-human");
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("drafts are titled by the enquirer's question, step with previous and next, and move on after a decision", async () => {
  const profiles = [{ id: "p1", agent_id: "ag-1", display_name: "Housing Desk", agent_type: "firm",
    jurisdictions: [], practice_areas: [], languages: [], publication_state: "published", verified: true }];
  const review = (id, text) => ({ review_id: id, reviewer_agent_id: "ag-1", recipient_agent_id: "client-agent",
    content_available: true, draft_content: text, content_hash: "a".repeat(64), hold_reason: null, state: "pending",
    subject: `Question ${id}` });
  const { view, sent } = await mountConsole({
    profiles,
    reviews: [review("rev-1", "First reply. More detail."), review("rev-2", "Second reply."), review("rev-3", "Third reply.")],
  });
  const button = (label) => view.root.findAllByType("button").find((b) => b.props["aria-label"] === label);
  const shown = () => textContent(view.root.findByProps({ className: "review-draft" }));
  try {
    const first = inboxItem(view, "Question rev-1");
    assert.match(textContent(first), /^“Question rev-1”/);
    assert.match(textContent(first), /To Housing Desk/);
    assert.doesNotMatch(textContent(first), /More detail/);
    assert.equal(shown(), "First reply. More detail.");
    assert.equal(button("Previous item").props.disabled, true);

    await TestRenderer.act(async () => button("Next item").props.onClick());
    assert.equal(shown(), "Second reply.");
    assert.match(textContent(view.toJSON()), /2 of 3/);

    // Rejecting the second opens the third, in the same view.
    const reject = view.root.findAllByType("button").find((b) => textContent(b) === "Reject");
    await TestRenderer.act(async () => reject.props.onClick());
    assert.deepEqual(sent, [["reject", "rev-2"]]);
    assert.equal(shown(), "Third reply.");
    assert.match(textContent(view.toJSON()), /2 of 2/);
    assert.equal(button("Next item").props.disabled, true);

    // Approving the last one falls back to the one before it.
    await TestRenderer.act(async () => view.root.findByProps({ id: "scope-rev-3" })
      .props.onChange({ target: { value: "scheduling" } }));
    const approve = view.root.findAllByType("button").find((b) => textContent(b) === "Approve & send");
    await TestRenderer.act(async () => approve.props.onClick());
    assert.deepEqual(sent[1], ["approve", "rev-3", "Third reply.", "scheduling"]);
    assert.equal(shown(), "First reply. More detail.");
    assert.match(textContent(view.toJSON()), /1 of 1/);
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("a taken-over conversation is listed once, named by what the enquirer asked (K6)", async () => {
  const asked = "Do you review tenancy agreements?";
  const { view } = await mountConsole({
    humanConversations: [
      { thread_id: "t1", review_id: "r1", subject: asked, agent_display_name: "Adeyemi Assistant" },
    ],
    conversations: [
      { thread_id: "t1", subject: asked, agent_display_name: "Adeyemi Assistant" },
      { thread_id: "t2", subject: null, agent_display_name: "Adeyemi Assistant" },
    ],
  });
  try {
    const tab = view.root.findByProps({ id: "tab-conversations" });
    assert.equal(textContent(tab), "Conversations2");
    await TestRenderer.act(async () => tab.props.onClick());
    const panel = textContent(view.root.findByProps({ id: "panel-conversations" }));
    assert.equal(panel.split(asked).length - 1, 1);
    assert.match(panel, /Under Your Control/);
    assert.match(panel, /Other Conversations/);
    assert.match(panel, /Enquiry/);
    assert.match(panel, /To Adeyemi Assistant/);
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("a draft that fails a check shows why, can't be approved, and offers Edit (K2/K3)", async () => {
  const reason = "This reply states a fee that isn't one of the fees in your published services.";
  const { view, sent } = await mountConsole({
    reviews: [{ review_id: "rev-fee", reviewer_agent_id: "ag-1", content_available: true,
      draft_content: "A first consultation costs 25,000 naira.", content_hash: "a".repeat(64),
      hold_reason: reason, state: "pending" }],
  });
  try {
    const text = textContent(view.toJSON());
    assert.match(text, /Needs editing/);
    assert.match(text, /25,000 naira/);
    assert.match(text, /published services/);
    // No private-drafts view while there are none.
    assert.equal(viewButton(view, "Private Drafts"), undefined);
    await TestRenderer.act(async () => view.root.findByProps({ id: "scope-rev-fee" })
      .props.onChange({ target: { value: "scheduling" } }));
    const buttons = view.root.findAllByType("button");
    const approve = buttons.find((b) => textContent(b) === "Approve & send");
    assert.equal(approve.props.disabled, true);
    const edit = buttons.find((b) => textContent(b) === "Edit");
    await TestRenderer.act(async () => edit.props.onClick());
    assert.deepEqual(sent, []);
    const conversation = view.root.findByProps({ "data-testid": "human-conversation" });
    assert.equal(conversation.props["data-review"], "rev-fee");
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("a practice section opened for the first time shows a loading state at once (N1)", async () => {
  const { view } = await mountConsole();
  const frames = [];
  const hadWindow = "window" in globalThis;
  globalThis.window = {
    requestAnimationFrame: (cb) => { frames.push(cb); return frames.length; },
    cancelAnimationFrame: () => {},
    setTimeout: (cb) => setTimeout(cb, 0),
    clearTimeout: (id) => clearTimeout(id),
    addEventListener: () => {},
    removeEventListener: () => {},
  };
  try {
    await TestRenderer.act(async () => view.root.findByProps({ id: "tab-connections" }).props.onClick());
    const panel = () => view.root.findByProps({ id: "panel-connections" });
    assert.match(textContent(panel()), /Loading/);
    assert.equal(view.root.findAllByProps({ "data-testid": "connections-panel" }).length, 0);
    await TestRenderer.act(async () => {
      frames.splice(0).forEach((cb) => cb());
      await new Promise((resolve) => setTimeout(resolve, 5));
    });
    assert.equal(view.root.findAllByProps({ "data-testid": "connections-panel" }).length, 1);
  } finally {
    if (!hadWindow) delete globalThis.window;
    await TestRenderer.act(async () => view.unmount());
  }
});
