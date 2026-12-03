import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const resolver = (id) => {
  if (id === "../lib/api") return { api: {} };
  if (id.endsWith(".css")) return {};
  return require(id);
};
const { MemoryPage } = loadSource("../src/components/MemoryPage.tsx", resolver);
const { MatterManage } = loadSource("../src/components/MatterManage.tsx", resolver);

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (typeof node === "object" && node.children) return textOf(node.children);
  return "";
}
const buttons = (root, label) => root.findAllByType("button").filter((b) => textOf(b.children).includes(label));
const button = (root, label) => buttons(root, label)[0];

function item(overrides) {
  return {
    id: "m1", memory_class: "profile", origin: "user_assertion", confirmation_state: "confirmed", state: "active",
    revision: 3, inquiry_id: null, fact_id: null, key: "contact_time", value: "mornings", source_turn_id: null,
    source_quote: null, source_pointer: null, provenance_event_id: null, attributed_to_agent_id: null,
    sensitivity: "ordinary", retention_state: "normal", applicable_date: null, supersedes_id: null, matters_using: [],
    ...overrides,
  };
}

function memoryClient(items, calls) {
  let list = items;
  return {
    async memories() { calls.push(["list"]); return { items: list, cross_session_preferences_enabled: false }; },
    async setCrossSessionMemory(enabled) { calls.push(["cross", enabled]); return { cross_session_preferences_enabled: enabled }; },
    async correctMemory(target, value) { calls.push(["correct", target.id, target.revision, value]); return item({ id: "m9", value }); },
    async disputeMemory(id) { calls.push(["dispute", id]); return item({ state: "disputed" }); },
    async keepMemory(id) { calls.push(["keep", id]); return item({}); },
    async forgetMemory(id) {
      calls.push(["forget", id]);
      list = list.filter((x) => x.id !== id);
      return { id: "t1", item_id: id, memory_class: "profile", inquiry_id: null, deleted_at: "2026-11-19T00:00:00Z",
        status: "complete", retention_reason: null, backup_expiry_note: null };
    },
    async rememberPreference(key, value) { calls.push(["remember", key, value]); return item({ key, value }); },
  };
}

test("memory page: groups items, shows quotes and history, toggles cross-session use", async () => {
  const calls = [];
  const client = memoryClient([
    item({}),
    item({ id: "m2", memory_class: "matter", origin: "extracted", key: "landlord", value: "Mr Ade",
      source_quote: "my landlord Mr Ade", matters_using: ["inq1"] }),
    item({ id: "m3", memory_class: "matter", state: "superseded", key: "landlord", value: "Mr Ada" }),
  ], calls);
  let r;
  await act(async () => { r = TestRenderer.create(React.createElement(MemoryPage, { client })); });
  const text = textOf(r.toJSON());
  for (const part of ["What Your Agent Remembers", "About you", "From your chats", "mornings", "Mr Ade",
    "my landlord Mr Ade", "History (1)", "Taken from your messages or documents"]) {
    assert.ok(text.includes(part), `missing ${part}`);
  }
  const toggle = r.root.findAll((n) => n.type === "input" && n.props.type === "checkbox")[0];
  assert.equal(toggle.props.checked, false);
  await act(async () => { toggle.props.onChange({ target: { checked: true } }); });
  assert.deepEqual(calls.find((c) => c[0] === "cross"), ["cross", true]);
  assert.equal(r.root.findAll((n) => n.type === "input" && n.props.type === "checkbox")[0].props.checked, true);
});

test("memory page: correct sends the item's revision; a stale revision reloads and explains", async () => {
  const calls = [];
  const client = memoryClient([item({})], calls);
  let r;
  await act(async () => { r = TestRenderer.create(React.createElement(MemoryPage, { client })); });
  await act(async () => { button(r.root, "Change").props.onClick(); });
  const input = r.root.findAll((n) => n.type === "input" && n.props.value === "mornings")[0];
  await act(async () => { input.props.onChange({ target: { value: "evenings" } }); });
  await act(async () => { r.root.findByProps({ className: "memory-edit" }).props.onSubmit({ preventDefault() {} }); });
  assert.deepEqual(calls.find((c) => c[0] === "correct"), ["correct", "m1", 3, "evenings"]);

  client.correctMemory = async () => { const e = new Error("stale"); e.status = 412; throw e; };
  await act(async () => { button(r.root, "Change").props.onClick(); });
  const again = r.root.findAll((n) => n.type === "input" && n.props.value === "mornings")[0];
  await act(async () => { again.props.onChange({ target: { value: "noon" } }); });
  await act(async () => { r.root.findByProps({ className: "memory-edit" }).props.onSubmit({ preventDefault() {} }); });
  assert.ok(textOf(r.toJSON()).includes("changed elsewhere"));
});

test("memory page: forgetting asks first; disputed items can be kept", async () => {
  const calls = [];
  const client = memoryClient([item({}), item({ id: "m4", state: "disputed", key: "employer", value: "Acme" })], calls);
  let r;
  await act(async () => { r = TestRenderer.create(React.createElement(MemoryPage, { client })); });
  await act(async () => { button(r.root, "Keep").props.onClick(); });
  assert.deepEqual(calls.find((c) => c[0] === "keep"), ["keep", "m4"]);

  await act(async () => { button(r.root, "Forget").props.onClick(); });
  assert.equal(calls.some((c) => c[0] === "forget"), false, "nothing forgotten before confirming");
  assert.ok(textOf(r.toJSON()).includes("This cannot be undone."));
  const confirm = r.root.findByProps({ className: "secondary danger" });
  await act(async () => { confirm.props.onClick(); });
  assert.deepEqual(calls.find((c) => c[0] === "forget"), ["forget", "m1"]);
  assert.ok(!textOf(r.toJSON()).includes("mornings"));
});

test("memory page: empty state when nothing is remembered", async () => {
  let r;
  await act(async () => { r = TestRenderer.create(React.createElement(MemoryPage, { client: memoryClient([], []) })); });
  assert.ok(textOf(r.toJSON()).includes("Nothing remembered yet"));
});

function exportRow(overrides) {
  return { id: "e1", matter_id: "inq1", matter_revision: 4, state: "ready", format_version: "1",
    exported_at: "2026-11-19T10:00:00Z", package_hash: "a".repeat(64), package_reference: null, stale_reason: null,
    package: null, ...overrides };
}

test("matter manage: makes a copy, downloads its JSON, and explains a stale export", async () => {
  const calls = [];
  const saved = [];
  const client = {
    async matterExports(id) { calls.push(["list", id]); return { exports: [exportRow({})] }; },
    async exportMatter(id) { calls.push(["export", id]); return exportRow({ id: "e2", package: { matter: { id } } }); },
    async matterExport(id, exportId) { calls.push(["get", id, exportId]); return exportRow({ package: { matter: { id } } }); },
    async setMatterMemory() { throw new Error("not used"); },
    async deleteMatter() { throw new Error("not used"); },
  };
  let r;
  await act(async () => {
    r = TestRenderer.create(React.createElement(MatterManage, {
      matterId: "inq1", matterTitle: "Deposit dispute", onDeleted: () => {}, client,
      saveFile: (name, contents) => saved.push([name, contents]),
    }));
  });
  await act(async () => { button(r.root, "Make a copy").props.onClick(); });
  assert.deepEqual(calls.find((c) => c[0] === "export"), ["export", "inq1"]);
  assert.equal(buttons(r.root, "Download").length, 2);
  // The older row has no inline package, so it is fetched first.
  await act(async () => { buttons(r.root, "Download")[1].props.onClick(); });
  assert.deepEqual(calls.find((c) => c[0] === "get"), ["get", "inq1", "e1"]);
  // Named by the chat and the day, not by an id or hash (manual test A11).
  assert.equal(saved[0][0], "Recourse - Deposit dispute - 2026-11-19.json");
  assert.ok(!textOf(r.toJSON()).includes("aaaaaaaaaaaa"), "no package hash in the list");
  assert.deepEqual(JSON.parse(saved[0][1]), { matter: { id: "inq1" } });

  client.exportMatter = async () => { const e = new Error("stale"); e.status = 409; throw e; };
  await act(async () => { button(r.root, "Make a copy").props.onClick(); });
  assert.ok(textOf(r.toJSON()).includes("changed while the copy was being made"));
});

test("matter manage: memory choice says which is in force; delete asks once more, in place", async () => {
  const calls = [];
  const deleted = [];
  const status = { id: "d1", matter_id: "inq1", deletion_generation: 1, state: "pending", committed_at: "x",
    completed_at: null, outstanding_retention_classes: ["backups"],
    retained_windows: [{ retention_class: "backups", window_kind: "backup", erased: false, expiry_state: "pending",
      disclosure: "Backups expire within 35 days." }], intents: [] };
  const client = {
    async matterExports() { return { exports: [] }; },
    async exportMatter() { throw new Error("not used"); },
    async matterExport() { throw new Error("not used"); },
    async setMatterMemory(id, exclude) {
      calls.push(["memory", id, exclude]);
      return { inquiry_id: id, exclude_from_long_term_memory: exclude, minimal_record_notice: "A minimal record is kept." };
    },
    async deleteMatter(id) { calls.push(["delete", id]); return status; },
  };
  let r;
  await act(async () => {
    r = TestRenderer.create(React.createElement(MatterManage, {
      matterId: "inq1", matterTitle: "Deposit dispute", onDeleted: (s) => deleted.push(s), client,
    }));
  });
  await act(async () => { button(r.root, "Keep this chat out").props.onClick(); });
  assert.deepEqual(calls[0], ["memory", "inq1", true]);
  assert.ok(textOf(r.toJSON()).includes("won't use facts from this chat in other chats"));

  assert.equal(button(r.root, "Keep this chat out").props["aria-checked"], true);

  // No typing DELETE (manual test A9): a normal confirm, and Keep it backs out.
  assert.equal(r.root.findAll((n) => n.type === "input").length, 0);
  assert.equal(r.root.findAllByProps({ className: "secondary danger" }).length, 0);
  await act(async () => { button(r.root, "Delete this chat").props.onClick(); });
  assert.ok(textOf(r.toJSON()).includes("can't be undone"));
  await act(async () => { button(r.root, "Keep it").props.onClick(); });
  assert.equal(calls.some((c) => c[0] === "delete"), false, "nothing deleted before confirming");
  await act(async () => { button(r.root, "Delete this chat").props.onClick(); });
  const del = () => r.root.findByProps({ className: "secondary danger" });
  await act(async () => { del().props.onClick(); });
  assert.deepEqual(calls.at(-1), ["delete", "inq1"]);
  assert.deepEqual(deleted, [status]);
  const text = textOf(r.toJSON());
  assert.ok(text.includes("still being removed"));
  assert.ok(text.includes("Backups expire within 35 days."));
});

test("ux-memory.css uses only semantic tokens", () => {
  const css = readFileSync(new URL("../src/styles/ux-memory.css", import.meta.url), "utf8");
  assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(css), false);
});

test("chat settings show which memory choice is in force when they open", async () => {
  // On 2026-11-26 neither button was marked: the dialog never read the current choice.
  const client = {
    async matterExports() { return { exports: [] }; },
    async exportMatter() { throw new Error("not used"); },
    async matterExport() { throw new Error("not used"); },
    async setMatterMemory() { throw new Error("not used"); },
    async matterMemory(id) { return { inquiry_id: id, exclude_from_long_term_memory: true, minimal_record_notice: "" }; },
    async deleteMatter() { throw new Error("not used"); },
  };
  let r;
  await act(async () => {
    r = TestRenderer.create(React.createElement(MatterManage, { matterId: "inq1", onDeleted: () => {}, client }));
  });
  assert.equal(button(r.root, "Keep this chat out").props["aria-checked"], true);
  assert.equal(button(r.root, "Allow remembering").props["aria-checked"], false);
  assert.ok(textOf(r.toJSON()).includes("won't use facts from this chat in other chats"));
  r.unmount();
});

test("memory page names the chat a memory came from and keeps typed names as typed", async () => {
  // On 2026-11-26 two "Jurisdiction: Rwanda" entries said only "used in 1 chat",
  // and a typed name was shown as "[Test] Preferred Contact Time".
  const calls = [];
  const client = memoryClient([
    item({ key: "[Test] preferred contact time" }),
    item({ id: "m2", memory_class: "matter", key: "jurisdiction", value: "Rwanda", matters_using: ["inq1"] }),
    item({ id: "m3", memory_class: "matter", key: "amount", value: "300,000 RWF", matters_using: ["inq1", "inq2"] }),
  ], calls);
  const matters = [{ id: "inq1", topic: null, jurisdiction: "Rwanda", status: "open", created_at: "",
    preview: "I rent a flat in Kigali" }];
  let r;
  await act(async () => { r = TestRenderer.create(React.createElement(MemoryPage, { client, matters })); });
  const text = textOf(r.toJSON());
  assert.ok(text.includes("[Test] preferred contact time"));
  assert.ok(text.includes("Jurisdiction"));
  assert.ok(text.includes("from “I rent a flat in Kigali”"));
  assert.ok(text.includes("used in 2 chats"));
  r.unmount();
});
