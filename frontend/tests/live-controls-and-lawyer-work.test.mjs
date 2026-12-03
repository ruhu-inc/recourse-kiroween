import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const { LiveAgentControls } = loadSource("../src/components/LiveAgentControls.tsx");
const noop = () => null;
const { lawyerOptions, latestScreening } = loadSource("../src/components/LawyerWork.tsx", (id) => {
  if (id === "../lib/api") return { api: {} };
  if (id === "../lib/documentNames") return { documentName: () => null };
  if (["./ScreeningStep", "./DirectChatPanel", "./SharedFilesPanel", "./ConsultationPanel"].includes(id)) {
    return { ScreeningStep: noop, DirectChatPanel: noop, SharedFilesPanel: noop, ConsultationPanel: noop };
  }
  return require(id);
});

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (typeof node === "object" && node.children) return textOf(node.children);
  return "";
}
const button = (root, label) => root.findAllByType("button").find((b) => textOf(b).includes(label));

const profile = { id: "p1", publication_state: "published", paused_at: null, suspended_at: null };
const draft = {
  state: "published", can_publish: true, revision: 4,
  scope: { jurisdictions: ["Lagos", "England & Wales"], topics: ["contracts", "employment"] },
  config: { id: "c3", version: 3, hash: "h", status: "published" },
  versions: [
    { id: "c3", version: 3, status: "published", content_hash: "a", has_policy: false, published_by_user_id: "u" },
    { id: "c2", version: 2, status: "revoked", content_hash: "b", has_policy: true, published_by_user_id: "u" },
    { id: "c1", version: 1, status: "draft", content_hash: "c", has_policy: false, published_by_user_id: null },
    { id: "c0", version: 0, status: "suspended", content_hash: "d", has_policy: false, published_by_user_id: "u" },
  ],
};

async function render(props) {
  let renderer;
  await act(async () => { renderer = TestRenderer.create(React.createElement(LiveAgentControls, props)); });
  return renderer;
}

test("live controls: pause, narrow with only narrowing fields, and roll back to an earlier published version", async () => {
  const calls = [];
  const renderer = await render({
    profile, draft, busy: false,
    onCommand: async (action, extra) => calls.push([action, extra]),
    onPause: async () => calls.push(["pause-profile"]),
    onResume: async () => calls.push(["resume-profile"]),
  });
  const root = renderer.root;
  assert.ok(!button(root, "Resume agent"));
  await act(async () => { button(root, "Pause agent").props.onClick(); });
  assert.deepEqual(calls.at(-1), ["pause-profile"]);

  const options = root.findAllByType("option").map((o) => o.props.value);
  assert.deepEqual(options, ["", "c2"], "only a previously published, not live, not suspended version");

  await act(async () => { button(root, "Narrow what it does").props.onClick(); });
  const apply = button(root, "Apply to live agent");
  assert.equal(apply.props.disabled, true, "nothing narrowed yet");
  const lagos = root.findAllByType("input").find((i) => i.props.type === "checkbox");
  await act(async () => { lagos.props.onChange(); });
  const form = root.findAll((n) => n.type === "form" && n.props["aria-label"] === "Narrow the live agent")[0];
  await act(async () => { form.props.onSubmit({ preventDefault() {} }); });
  assert.equal(calls.at(-1)[0], "restrict");
  assert.deepEqual(calls.at(-1)[1].restrictions.remove_jurisdictions, ["Lagos"]);
  assert.equal(calls.at(-1)[1].restrictions.prohibit_all, false);

  const select = root.findByType("select");
  await act(async () => { select.props.onChange({ target: { value: "c2" } }); });
  const rollback = root.findAll((n) => n.type === "form" && n.props.className === "live-rollback")[0];
  await act(async () => { rollback.props.onSubmit({ preventDefault() {} }); });
  assert.deepEqual(calls.at(-1), ["rollback", { target_config_id: "c2" }]);
});

test("live controls: a paused agent resumes; a suspended one cannot; a draft without history shows nothing", async () => {
  const calls = [];
  const handlers = { onCommand: async () => {}, onPause: async () => {}, onResume: async () => calls.push("resume") };
  let r = await render({ ...handlers, busy: false, draft, profile: { ...profile, publication_state: "paused", paused_at: "2026-11-19" } });
  await act(async () => { button(r.root, "Resume agent").props.onClick(); });
  assert.deepEqual(calls, ["resume"]);

  r = await render({ ...handlers, busy: false, draft,
    profile: { ...profile, publication_state: "suspended", suspended_at: "x", suspension_reason: "Under review" } });
  const text = textOf(r.toJSON());
  assert.ok(text.includes("Under review"));
  assert.ok(!button(r.root, "Resume agent") && !button(r.root, "Pause agent") && !button(r.root, "Open as draft"));

  r = await render({ ...handlers, busy: false, profile: { ...profile, publication_state: "draft" },
    draft: { ...draft, state: "draft", versions: [] } });
  assert.equal(r.toJSON(), null);
});

test("lawyer options: started checks first, suggested names win, latest check per lawyer", () => {
  const matches = [{ agent_id: "a", display_name: "Amara" }, { agent_id: "b", display_name: "Bello" }];
  const screenings = [
    // Newest first, as the API lists them.
    { id: "s3", recipient_agent_id: "b", status: "cleared" },
    { id: "s2", recipient_agent_id: "c", status: "requested" },
    { id: "s1", recipient_agent_id: "b", status: "unavailable" },
  ];
  assert.deepEqual(lawyerOptions(matches, screenings).map((o) => o.agent_id), ["b", "c", "a"]);
  assert.equal(lawyerOptions(matches, screenings)[0].display_name, "Bello");
  assert.equal(latestScreening(screenings, "b").id, "s3");
  assert.equal(latestScreening(screenings, "a"), null);
});
