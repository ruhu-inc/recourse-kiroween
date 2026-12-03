import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const row = (state) => ({ request_id: "request", task_id: "task", state });
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function mount(api, onSettled = async () => {}, interval = 3) {
  const { useConversationWork } = loadSource("../src/lib/useConversationWork.ts", (id) =>
    id === "./api" ? { api } : require(id));
  let current;
  function View({ matterId }) {
    current = useConversationWork(matterId, onSettled, interval);
    return null;
  }
  let renderer;
  await TestRenderer.act(async () => {
    renderer = TestRenderer.create(React.createElement(View, { matterId: "a" }));
  });
  return {
    get current() { return current; },
    async select(matterId) {
      await TestRenderer.act(async () => renderer.update(React.createElement(View, { matterId })));
    },
    async close() { await TestRenderer.act(async () => renderer.unmount()); },
  };
}

test("reopening discovers pending work and polling stops once it settles", async () => {
  let state = "queued";
  let calls = 0;
  const settled = [];
  const view = await mount({ conversationRequests: async () => { calls++; return [row(state)]; } },
    async (id) => { settled.push(id); });
  try {
    assert.equal(view.current.pending.state, "queued");
    state = "done";
    await TestRenderer.act(async () => { await pause(20); });
    assert.equal(view.current.pending, null);
    assert.deepEqual(settled, ["a"]);
    const stopped = calls;
    await pause(15);
    assert.equal(calls, stopped);
  } finally { await view.close(); }
});

test("late responses from another matter never enter the selected view", async () => {
  let finish;
  const view = await mount({ conversationRequests: (id) => id === "a" ?
    new Promise((resolve) => { finish = resolve; }) : Promise.resolve([]) });
  try {
    await view.select("b");
    await TestRenderer.act(async () => { finish([row("running")]); });
    assert.deepEqual(view.current.requests, []);
  } finally { await view.close(); }
});

test("a lost acceptance response reuses its request ID on an identical retry", async () => {
  const sent = [];
  const view = await mount({
    conversationRequests: async () => [],
    ask: async (...args) => {
      sent.push(args);
      if (sent.length === 1) throw new Error("synthetic lost response");
      return row("queued");
    },
  });
  try {
    await TestRenderer.act(async () => {
      await assert.rejects(view.current.submit("same message"), /lost response/);
    });
    await TestRenderer.act(async () => { await view.current.submit("same message"); });
    assert.equal(sent.length, 2);
    assert.equal(sent[0][2], sent[1][2]);
    assert.match(sent[0][2], /^[0-9a-f-]{36}$/);
  } finally { await view.close(); }
});

test("closing the view stops polling without cancelling the durable task", async () => {
  let reads = 0;
  const controls = [];
  const view = await mount({
    conversationRequests: async () => { reads++; return [row("running")]; },
    controlTask: async (...args) => controls.push(args),
  }, undefined, 50);
  await view.close();
  const stopped = reads;
  await pause(60);
  assert.equal(reads, stopped);
  assert.deepEqual(controls, []);
});

test("pause and resume use the saved task and stop/start polling", async () => {
  let state = "queued";
  const controls = [];
  const view = await mount({
    conversationRequests: async () => [row(state)],
    controlTask: async (id, action) => { controls.push([id, action]);
      state = action === "pause" ? "paused" : "queued"; },
  }, undefined, 50);
  try {
    await TestRenderer.act(async () => { await view.current.control("pause"); });
    assert.equal(view.current.pending.state, "paused");
    await TestRenderer.act(async () => { await view.current.control("resume"); });
    assert.equal(view.current.pending.state, "queued");
    assert.deepEqual(controls, [["task", "pause"], ["task", "resume"]]);
  } finally { await view.close(); }
});

test("Try again runs the failed reply again for the same request, not a new message", async () => {
  let state = "failed";
  const sent = [];
  const view = await mount({
    conversationRequests: async () => [row(state)],
    ask: async (...args) => { sent.push(["ask", ...args]); return row("queued"); },
    rerunReply: async (...args) => { sent.push(["rerun", ...args]); state = "queued";
      return { ...row("queued"), task_id: "task-2" }; },
  });
  try {
    assert.equal(view.current.requests[0].state, "failed");
    await TestRenderer.act(async () => { await view.current.rerun(view.current.requests[0], "a"); });
    assert.deepEqual(sent, [["rerun", "a", "request", "task"]]);
    assert.equal(view.current.pending?.state, "queued");
  } finally { await view.close(); }
});
