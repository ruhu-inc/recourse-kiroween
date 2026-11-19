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
} = {}) {
  const sent = [];
  const screeningVersions = [];
  let currentReviews = [...reviews];

  const api = {
    myProfiles: async () => [],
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

function textContent(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textContent).join("");
  return textContent(node.children);
}

test("master-detail inbox groups reviews, private drafts, and conversations with status badges", async () => {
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
    assert.match(rendered, /Needs your review \(2\)/);
    assert.match(rendered, /Private drafts \(1\)/);
    assert.match(rendered, /Conversations \(2\)/);
    assert.match(rendered, /Ready to review/);
    assert.match(rendered, /Access held/);
    assert.match(rendered, /Private draft/);
    assert.match(rendered, /Human control/);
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
    const split = () => view.root.findByProps({ className: "ux-console-split" });
    assert.equal(split().props["data-mobile-view"], "list");

    const privateItem = view.root
      .findAllByType("button")
      .find((b) => textContent(b).includes("Private draft 1"));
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

    const convItem = view.root
      .findAllByType("button")
      .find((b) => textContent(b).includes("Litigation Desk"));
    await TestRenderer.act(async () => convItem.props.onClick());

    assert.equal(split().props["data-mobile-view"], "detail");
    const convDetail = view.root.findByProps({ "data-testid": "human-conversation" });
    assert.equal(convDetail.props["data-thread"], "th-human");
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});
