// Fixes from the manual test of 2 December 2026 (docs/handoff/manual-test-2026-12-02.md):
// wording, guests, sign-in, account, and the details panel.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (typeof node === "object" && node.children) return textOf(node.children);
  return "";
}
const buttons = (root, label) => root.findAllByType("button").filter((b) => textOf(b.children).includes(label));

test("F2: an unnamed agent is 'your agent' in a sentence; a chosen name is used as it is", () => {
  const { chosenAgentName, agentInSentence } = loadSource("../src/lib/agentName.ts");
  assert.equal(chosenAgentName("Personal agent"), null);
  assert.equal(chosenAgentName("  "), null);
  assert.equal(chosenAgentName("Ada"), "Ada");
  assert.equal(agentInSentence("Personal agent", "Your agent"), "your agent");
  assert.equal(agentInSentence("Personal agent", "Your agent", { start: true }), "Your agent");
  assert.equal(agentInSentence(null, "O seu agente"), "o seu agente");
  assert.equal(agentInSentence("Ada", "Your agent"), "Ada");

  // No sentence in the app puts the raw API name in the middle.
  const app = read("../src/App.tsx");
  assert.match(app, /Tell \$\{agentMid\} what happened/);
  assert.match(app, /placeholderChat", \{ agent: agentMid \}/);
  assert.doesNotMatch(app, /agentName=\{agent\?\.display_name\}/);
});

test("F2: people can name their agent in Settings, and the name is saved through the API", async () => {
  const { SettingsDialog } = loadSource("../src/components/SettingsDialog.tsx", (id) => require(id));
  const saved = [];
  let view;
  act(() => {
    view = TestRenderer.create(React.createElement(SettingsDialog, {
      agentName: "Personal agent", onRenameAgent: async (name) => { saved.push(name); }, onClose: () => {},
      handle: "quiet-river-482", onOpenHandle: () => saved.push("handle"),
    }));
  });
  const text = textOf(view.toJSON());
  assert.ok(text.includes("Only you see how your agent looks"), text);
  assert.ok(!text.includes("Personal agent"));
  // A1: the private handle lives here, with what it is for.
  assert.ok(text.includes("@quiet-river-482 is your account's own name"));
  // A8: help and a way to reach us.
  assert.ok(text.includes("Is Recourse a lawyer?"));
  assert.ok(view.root.findAll((n) => n.type === "a" && n.props.href === "mailto:hello@ruhu.ai").length === 1);

  const input = view.root.findByProps({ id: "settings-agent-name" });
  act(() => input.props.onChange({ target: { value: "  Ada " } }));
  const form = view.root.findByType("form");
  await act(async () => { await form.props.onSubmit({ preventDefault() {} }); });
  assert.deepEqual(saved, ["Ada"]);
  assert.ok(textOf(view.toJSON()).includes("Name saved."));
  act(() => buttons(view.root, "Change Handle")[0].props.onClick());
  assert.deepEqual(saved, ["Ada", "handle"]);
  view.unmount();
});

test("A9: a chat is renamed in place; Escape keeps the old name", async () => {
  const { ChatTitle } = loadSource("../src/components/ChatTitle.tsx", (id) => require(id));
  const renamed = [];
  let view;
  act(() => {
    view = TestRenderer.create(React.createElement(ChatTitle, {
      title: "My landlord won't return my deposit", chosen: null,
      onRename: async (name) => { renamed.push(name); },
    }));
  });
  act(() => view.root.findByProps({ "aria-label": "Rename chat" }).props.onClick());
  let input = view.root.findByType("input");
  assert.equal(input.props.value, "My landlord won't return my deposit");
  act(() => input.props.onKeyDown({ key: "Escape", preventDefault() {}, stopPropagation() {} }));
  assert.equal(view.root.findAllByType("input").length, 0);
  assert.deepEqual(renamed, []);

  act(() => view.root.findByProps({ "aria-label": "Rename chat" }).props.onClick());
  input = view.root.findByType("input");
  act(() => input.props.onChange({ target: { value: "Deposit dispute" } }));
  await act(async () => { await view.root.findByType("form").props.onSubmit({ preventDefault() {} }); });
  assert.deepEqual(renamed, ["Deposit dispute"]);
  view.unmount();

  // Guests can't rename: no pencil.
  act(() => { view = TestRenderer.create(React.createElement(ChatTitle, { title: "Chat" })); });
  assert.equal(view.root.findAllByProps({ "aria-label": "Rename chat" }).length, 0);
  view.unmount();
});

test("A9, A11: the chat's own name comes first, and an export is named by chat and day", () => {
  const { matterTitle } = loadSource("../src/lib/matters.ts");
  assert.equal(matterTitle({ title: "Deposit dispute", topic: "tenancy", jurisdiction: "Nigeria" }), "Deposit dispute");
  assert.equal(matterTitle({ title: null, topic: "tenancy", jurisdiction: "Nigeria" }), "tenancy");
  const { exportFileName } = loadSource("../src/lib/chatTitle.ts");
  assert.equal(exportFileName("Deposit: dispute / Lagos", "2026-12-03T10:00:00Z"),
    "Recourse - Deposit dispute Lagos - 2026-12-03.json");
  assert.equal(exportFileName(null, "2026-12-03"), "Recourse - Chat - 2026-12-03.json");
});

test("G2: a guest's Notifications page asks them to sign in instead of showing a refresh error", () => {
  const { NotificationsPanel } = loadSource("../src/components/NotificationsPanel.tsx", (id) => require(id));
  const calls = [];
  let view;
  act(() => {
    view = TestRenderer.create(React.createElement(NotificationsPanel, {
      notifications: [], unreadCount: 0, loading: false, error: "Notifications could not be refreshed right now.",
      onRefresh: () => calls.push("refresh"), onMarkRead: () => {}, onOpenNotice: () => {},
      onSignIn: () => calls.push("sign-in"),
    }));
  });
  const text = textOf(view.toJSON());
  assert.ok(text.includes("Sign in to see notifications"));
  assert.ok(!text.includes("could not be refreshed"));
  assert.equal(view.root.findAll((n) => n.props.role === "alert").length, 0);
  act(() => buttons(view.root, "Sign in")[0].props.onClick());
  assert.deepEqual(calls, ["sign-in"]);
  view.unmount();
});

test("G1, G3: guests are told before typing, policy links open apart, and the dev server serves them", () => {
  const app = read("../src/App.tsx");
  assert.match(app, /guestChatAvailable\(\)/);
  assert.match(app, /t\("guest\.needsAccount"\)/);
  assert.match(app, /href="\/privacy-policy\/" target="_blank"/);
  assert.match(app, /rememberGuestDraft/);
  const vite = read("../vite.config.ts");
  assert.match(vite, /configureServer\(server\) \{ server\.middlewares\.use\(folderIndex\); \}/);
});

test("S2–S4: sign-in has an 'or' divider, a drawn Google logo, the app's own field messages and the rules", () => {
  const auth = read("../src/lib/firebaseAuth.tsx");
  assert.match(auth, /className="auth-divider"/);
  assert.match(auth, /function GoogleLogo\(\)/);
  assert.doesNotMatch(auth, /<img[^>]+google/i);
  assert.match(auth, /noValidate/);
  assert.doesNotMatch(auth, /\brequired\b/);
  assert.match(auth, /At least \{PASSWORD_MIN\} characters\./);
  assert.match(auth, /href="\/terms-of-service\/"/);
  assert.match(auth, /href="\/privacy-policy\/"/);
  // S1: a Google window left open can be cancelled.
  assert.match(auth, /function cancelGoogle\(\)/);
});

test("A5: a person sees replies left today in plain words, not tokens or dollars", () => {
  const { allowanceLeftPct, allowanceSentence } = loadSource("../src/components/UsageBudgetsPanel.tsx", (id) => require(id));
  const today = {
    max_tokens: 1000, tokens_available: 800, max_cost_usd_nanos: 100, cost_available_usd_nanos: 40,
    max_model_calls: 10, model_calls_available: 9,
  };
  assert.equal(allowanceLeftPct(today), 40);
  assert.equal(allowanceSentence(40), "Fewer than half of today's replies are left.");
  assert.equal(allowanceSentence(100), "All of today's replies are left.");
  assert.equal(allowanceLeftPct({ ...today, cost_available_usd_nanos: 0 }), 0);
  assert.equal(allowanceSentence(0), "No replies are left today.");
  assert.match(read("../src/App.tsx"), /<UsageBudgetsPanel scope="personal" showDetails=\{isOperator\} \/>/);
});

test("A5: a person sees about how many replies are left today, from the server's count", () => {
  const { repliesLeftSentence } = loadSource("../src/components/UsageBudgetsPanel.tsx", (id) => require(id));
  assert.equal(repliesLeftSentence(12), "About 12 replies left today.");
  assert.equal(repliesLeftSentence(1), "About 1 reply left today.");
  assert.equal(repliesLeftSentence(0), "No replies left today.");
  const panel = read("../src/components/UsageBudgetsPanel.tsx");
  assert.match(panel, /today\.replies_available/);
  assert.match(panel, /Your allowance starts again at \{resetTime\(today\.resets_at\)\}/);
});

test("K11: Find a lawyer leads with the firm and leaves out tags its reasons already name", () => {
  const { notInReasons } = loadSource("../src/components/LawyerDirectory.tsx", (id) => require(id));
  assert.deepEqual(notInReasons(["tenancy", "employment"], ["Handles tenancy"]), ["employment"]);
  const source = read("../src/components/LawyerDirectory.tsx");
  assert.match(source, /const name = a\.owner_display_name\?\.trim\(\) \|\| a\.display_name;/);
});

test("I5: buttons and long labels wrap inside the details panel instead of running off it", () => {
  const inspector = read("../src/styles/ux-inspector.css");
  const rule = inspector.match(/\.inspector-body :is\(\.primary, \.secondary, button:not\(\[class\]\)\) \{[^}]*\}/);
  assert.ok(rule, "panel buttons have a wrapping rule");
  assert.match(rule[0], /white-space: normal/);
  assert.match(rule[0], /max-width: 100%/);
  assert.match(rule[0], /min-width: 0/);
  assert.match(inspector, /\.inspector-body \.link-btn \{[^}]*white-space: normal/);
  assert.match(read("../src/styles/ux-lawyer-work.css"), /\.lawyer-work-ask > \.secondary \{[^}]*white-space: normal/);
  assert.match(read("../src/components/LawyerWork.tsx"), /className="lawyer-work-ask"/);
});

test("C8, I1, I5, L2: toasts clear the composer, details slide over at mid widths and wrap", () => {
  const css = read("../src/styles.css");
  assert.match(css, /\.toaster \{[^}]*top: calc\(/);
  assert.doesNotMatch(css.match(/\.toaster \{[^}]*\}/)[0], /bottom:/);
  assert.match(css, /\.directory-search input:not\(\[type="checkbox"\]\):not\(\[type="radio"\]\) \{[^}]*border: 0/);
  const inspector = read("../src/styles/ux-inspector.css");
  assert.match(inspector, /@media \(min-width: 861px\) and \(max-width: 1100px\)/);
  assert.match(inspector, /\.inspector-body \{ overflow-x: hidden; \}/);
  const source = read("../src/components/MatterInspector.tsx");
  assert.doesNotMatch(source, /<kbd/);
  assert.match(source, /<h2 className="inspector-title">Details<\/h2>/);
});
