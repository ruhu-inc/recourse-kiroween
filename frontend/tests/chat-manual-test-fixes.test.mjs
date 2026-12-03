// Chat fixes from the 2 December manual test: the message you send shows at
// once (C1), waiting says what is happening (C2), the latest reply offers a
// research check (C3), research requests are marked as such (I4), a reply cut
// short says so (C9), and facts read in plain words (C5).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { renderToStaticMarkup } from "react-dom/server";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const { MatterTimeline, WORKING_STAGES } = loadSource("../src/components/MatterTimeline.tsx",
  (id) => (id === "./MessageContent" ? { MessageContent: ({ text }) => text } : require(id)));
const { turnContent } = loadSource("../src/lib/turnContent.ts");
const { factLabel, factValue } = loadSource("../src/lib/factLabels.ts");
const { stateSuggestion } = loadSource("../src/lib/factCheck.ts");
const { mergeRepeats } = loadSource("../src/lib/factGroups.ts");

const turn = (role, kind, text, data = {}) => ({ id: "t", role, kind, text, data, seq: 1 });

test("a research question is marked as a research request, not as something the person typed", () => {
  assert.deepEqual(turnContent(turn("user", "research_question", "Can they keep my deposit?")),
    { kind: "user", text: "Can they keep my deposit?", research: true });
  assert.deepEqual(turnContent(turn("user", null, "Hello")), { kind: "user", text: "Hello" });
  assert.equal(turnContent(turn("agent", "legal_assessment", "Found")).research, true);
  assert.equal(turnContent(turn("agent", null, "Part", { cut_short: true })).cutShort, true);
  const html = renderToStaticMarkup(React.createElement(MatterTimeline, {
    items: [{ kind: "user", text: "Can they keep my deposit?", research: true }],
  }));
  assert.match(html, /Research request/);
  assert.match(html, /msg-research/);
});

test("a message being sent shows at once, marked as sending", () => {
  const html = renderToStaticMarkup(React.createElement(MatterTimeline, {
    items: [{ kind: "user", text: "My landlord kept my deposit", sending: true }],
  }));
  assert.match(html, /My landlord kept my deposit/);
  assert.match(html, /Sending…/);
  assert.match(html, /is-sending/);
});

test("waiting for a reply says what your agent is doing", () => {
  const html = renderToStaticMarkup(React.createElement(MatterTimeline, {
    items: [{ kind: "user", text: "Hi" }], working: "Ada is preparing a response",
  }));
  assert.match(html, /Reading your message…/);
  assert.deepEqual(WORKING_STAGES.map((s) => s.key),
    ["chat.statusReading", "chat.statusChecking", "chat.statusWriting"]);
});

test("the latest reply offers a research check on the question it answered", () => {
  const asked = [];
  let view;
  TestRenderer.act(() => { view = TestRenderer.create(React.createElement(MatterTimeline, {
    items: [
      { kind: "user", text: "First question" },
      { kind: "agent", text: "First reply" },
      { kind: "user", text: "Can my landlord keep the deposit?" },
      { kind: "agent", text: "Here is what we can do now" },
    ],
    onResearch: (q) => asked.push(q),
  })); });
  const buttons = view.root.findAll((n) => n.type === "button" && n.props.className === "secondary small");
  assert.equal(buttons.length, 1, "only under the latest reply");
  assert.equal(buttons[0].children.join(""), "Start a Research Check");
  TestRenderer.act(() => buttons[0].props.onClick());
  assert.deepEqual(asked, ["Can my landlord keep the deposit?"]);
  // Not under a research answer.
  TestRenderer.act(() => view.update(React.createElement(MatterTimeline, {
    items: [{ kind: "user", text: "Q", research: true }, { kind: "agent", text: "A", research: true }],
    onResearch: (q) => asked.push(q),
  })));
  assert.equal(view.root.findAll((n) => n.type === "button" && n.props.className === "secondary small").length, 0);
  view.unmount();
});

test("facts read in plain words, values in sentence case", () => {
  assert.equal(factLabel("counterparty"), "The other side");
  assert.equal(factLabel("contract_type"), "Type of agreement");
  assert.equal(factValue("landlord"), "Landlord");
  assert.equal(factValue("flat rental"), "Flat rental");
  assert.equal(factValue("human_required"), "Human required");
  assert.equal(factValue("iPhone 12"), "iPhone 12");
  assert.equal(factValue("500,000 naira"), "500,000 naira");
});

test("a state named for a Nigerian matter is offered with the state", () => {
  const j = (value, quote) => ({ key: "jurisdiction", value, source_quote: quote });
  assert.equal(stateSuggestion(j("Nigeria", "I rent a flat in Lagos")), "Lagos State, Nigeria");
  assert.equal(stateSuggestion(j("Lagos, Nigeria", null)), "Lagos State, Nigeria");
  assert.equal(stateSuggestion(j("Nigeria", "my office in Port Harcourt")), "Rivers State, Nigeria");
  assert.equal(stateSuggestion(j("Nigeria", "a shop in Abuja")), "Federal Capital Territory, Nigeria");
  assert.equal(stateSuggestion(j("Lagos State, Nigeria", "in Lagos")), null, "already the state");
  assert.equal(stateSuggestion(j("Nigeria", "somewhere in Nigeria")), null, "no state named");
  assert.equal(stateSuggestion(j("Kenya", "Nairobi")), null);
  assert.equal(stateSuggestion({ key: "amount", value: "Nigeria", source_quote: "Lagos" }), null);
});

test("repeats of the same fact merge, whatever their case and spacing", () => {
  const merged = mergeRepeats([
    { key: "contract_type", value: "tenancy agreement" },
    { key: "contract_type", value: "Tenancy  agreement." },
    { key: "contract_type", value: "flat rental" },
  ]);
  assert.equal(merged.length, 2);
  assert.equal(merged[0].repeats.length, 1);
});

test("D9: a reply cut short says so in the person's language, once, also for old replies", () => {
  const { LEGACY_CUT_SHORT_NOTE } = loadSource("../../packages/core/src/timeline.ts");
  const old = turnContent(turn("agent", null, "Part" + LEGACY_CUT_SHORT_NOTE, { cut_short: true }));
  assert.deepEqual(old, { kind: "agent", text: "Part", cutShort: true });
  const fresh = turnContent(turn("agent", null, "Part", { cut_short: true }));
  assert.deepEqual(fresh, { kind: "agent", text: "Part", cutShort: true });
  // A reply that happens to end the same way but was not cut short is left alone.
  assert.equal(turnContent(turn("agent", null, "Part" + LEGACY_CUT_SHORT_NOTE)).text,
    "Part" + LEGACY_CUT_SHORT_NOTE);
  const html = renderToStaticMarkup(React.createElement(MatterTimeline, { items: [old] }));
  assert.equal(html.match(/This reply was cut short/g)?.length, 1);
  assert.match(html, /Ask your agent to carry on/);
  assert.doesNotMatch(renderToStaticMarkup(React.createElement(MatterTimeline, {
    items: [{ kind: "agent", text: "Whole" }] })), /cut short/);
  for (const lang of ["en", "fr", "pt", "ar", "sw"]) {
    const source = read(`../src/i18n/messages/${lang}.ts`);
    assert.match(source, /\n    cutShort: "/, lang);
    assert.match(source, /\n    noReply: "/, lang);
  }
});

test("D10: a message whose reply failed says so under it, with Try again that reruns it", () => {
  const retried = [];
  let view;
  TestRenderer.act(() => { view = TestRenderer.create(React.createElement(MatterTimeline, {
    items: [{ kind: "user", text: "First", turnId: "t1" }, { kind: "agent", text: "Reply" },
      { kind: "user", text: "Second", turnId: "t2", noReply: true }],
    onRetryReply: () => retried.push("again"),
  })); });
  const markers = view.root.findAll((n) => n.props.className === "msg-meta msg-no-reply");
  assert.equal(markers.length, 1);
  const button = markers[0].findByType("button");
  assert.equal(button.props.children, "Try Again");
  TestRenderer.act(() => button.props.onClick());
  assert.deepEqual(retried, ["again"]);
  view.unmount();
  const app = read("../src/App.tsx");
  assert.match(app, /await conversation\.rerun\(failedReply, id\)/);
  assert.doesNotMatch(app, /send\(lastAsked\.text\)/);
  assert.match(app, /onRetryReply=\{busy \? undefined : \(\) => void retryReply\(\)\}/);
});
