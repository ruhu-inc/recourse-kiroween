import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

class FakeApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function loadNotificationsLib() {
  return loadSource("../src/lib/notifications.ts", (id) => require(id));
}

function loadNotificationsHook(api) {
  const notifLib = loadNotificationsLib();
  return loadSource("../src/lib/useNotifications.ts", (id) => {
    if (id === "./api") return { api, ApiError: FakeApiError };
    if (id === "./notifications") return notifLib;
    return require(id);
  });
}

function loadNotificationsPanel() {
  const notifLib = loadNotificationsLib();
  const icon = () => null;
  return loadSource("../src/components/NotificationsPanel.tsx", (id) => {
    if (id === "../lib/notifications") return notifLib;
    if (id === "lucide-react") {
      return { Bell: icon, Check: icon, ChevronRight: icon, ExternalLink: icon, RefreshCw: icon };
    }
    return require(id);
  });
}

function notice(overrides = {}) {
  return {
    id: "n1",
    type: "screening_updated",
    object_type: "screening",
    object_id: "scr_opaque_1",
    status_code: "screening_cleared",
    created_at: "2026-11-19T10:00:00Z",
    read_at: null,
    deduplication_key: "screening_updated:screening:scr_opaque_1:r2:u1",
    matter_id: "mat_opaque_1",
    task_id: null,
    ...overrides,
  };
}

test("newest-first ordering, duplicate suppression and safe fields only", () => {
  const { projectNotifications } = loadNotificationsLib();
  const projected = projectNotifications([
    notice({
      id: "n_old",
      created_at: "2026-11-19T08:00:00Z",
      deduplication_key: "k_old",
      status_code: "consent_required",
      type: "exact_consent_requested",
      // Attempted private value injection must never surface in projection.
      client_name: "Secret Client Alice",
      party_name: "Secret Counterparty Corp",
      matter_narrative: "Confidential dismissal narrative",
      fact_value: "Salary 250000",
      document_name: "Termination_Agreement_Final.pdf",
      quote: "Exact private quote",
      draft: "Private draft letter",
      package: { parties: ["Secret Counterparty Corp"] },
    }),
    notice({
      id: "n_dup_older",
      created_at: "2026-11-19T09:00:00Z",
      deduplication_key: "k_shared",
    }),
    notice({
      id: "n_dup_newer",
      created_at: "2026-11-19T11:00:00Z",
      deduplication_key: "k_shared",
    }),
  ]);

  assert.equal(projected.length, 2);
  assert.deepEqual(
    projected.map((n) => n.id),
    ["n_dup_newer", "n_old"],
  );
  assert.equal(projected[0].typeLabel, "Conflict screening update");
  assert.equal(projected[0].statusText, "Conflict screening cleared");
  assert.equal(projected[1].typeLabel, "Disclosure consent");
  assert.equal(projected[1].statusText, "Exact disclosure consent required");

  const serialized = JSON.stringify(projected);
  for (const secret of [
    "Secret Client Alice",
    "Secret Counterparty Corp",
    "Confidential dismissal narrative",
    "Salary 250000",
    "Termination_Agreement_Final.pdf",
    "Exact private quote",
    "Private draft letter",
  ]) {
    assert.equal(serialized.includes(secret), false, `leaked: ${secret}`);
  }
});

test("unknown type and status_code fall back to safe labels without echoing prose", () => {
  const { projectNotification } = loadNotificationsLib();
  const projected = projectNotification(
    notice({
      type: "Alice vs Bob private event",
      status_code: "Confidential draft text",
    }),
  );
  assert.equal(projected.typeLabel, "Notice");
  assert.equal(projected.statusText, "State update available");
});

test("mark-read updates list and unread count strictly from authorised server response", async () => {
  const readCalls = [];
  const serverNotice = notice({ id: "n1", read_at: null });
  const api = {
    listNotifications: async () => ({ notifications: [serverNotice], unread_count: 1 }),
    markNotificationRead: async (id) => {
      readCalls.push(id);
      return {
        notification: { ...serverNotice, read_at: "2026-11-19T10:05:00Z" },
        unread_count: 0,
      };
    },
  };
  const { useNotifications } = loadNotificationsHook(api);
  let state;
  function Harness() {
    state = useNotifications(0);
    return null;
  }
  let renderer;
  await TestRenderer.act(async () => {
    renderer = TestRenderer.create(React.createElement(Harness));
  });
  try {
    assert.equal(state.unreadCount, 1);
    assert.equal(state.notifications.length, 1);
    assert.equal(state.notifications[0].isUnread, true);

    await TestRenderer.act(async () => {
      const ok = await state.markRead("n1");
      assert.equal(ok, true);
    });
    assert.deepEqual(readCalls, ["n1"]);
    assert.equal(state.unreadCount, 0);
    assert.equal(state.notifications[0].isUnread, false);
  } finally {
    await TestRenderer.act(async () => renderer.unmount());
  }
});

test("omitted unauthorised notice is removed on refresh or 404 without revealing existence", async () => {
  let serverRows = [notice({ id: "n_auth" }), notice({ id: "n_revoked", deduplication_key: "k2" })];
  const api = {
    listNotifications: async () => ({
      notifications: serverRows,
      unread_count: serverRows.length,
    }),
    markNotificationRead: async (id) => {
      if (id === "n_revoked") throw new FakeApiError(404, "Not found");
      return { notification: { ...serverRows[0], read_at: "2026-11-19T10:10:00Z" }, unread_count: 0 };
    },
  };
  const { useNotifications } = loadNotificationsHook(api);
  let state;
  function Harness() {
    state = useNotifications(0);
    return null;
  }
  let renderer;
  await TestRenderer.act(async () => {
    renderer = TestRenderer.create(React.createElement(Harness));
  });
  try {
    assert.equal(state.notifications.length, 2);
    // Simulate authority withdrawal on server, then client attempts mark-read -> 404.
    serverRows = [notice({ id: "n_auth" })];
    await TestRenderer.act(async () => {
      const ok = await state.markRead("n_revoked");
      assert.equal(ok, false);
    });
    assert.deepEqual(
      state.notifications.map((n) => n.id),
      ["n_auth"],
    );
    assert.equal(state.unreadCount, 1);
    assert.equal(state.error, null);
  } finally {
    await TestRenderer.act(async () => renderer.unmount());
  }
});

test("panel renders safe fields, marks read, opens via opaque ID with no URL/title/log leak", async () => {
  const { projectNotifications } = loadNotificationsLib();
  const { NotificationsPanel } = loadNotificationsPanel();

  const items = projectNotifications([
    notice({
      id: "n_open",
      type: "exact_consent_requested",
      status_code: "consent_required",
      matter_id: "mat_opaque_42",
      task_id: "task_opaque_7",
      created_at: "2026-11-19T12:00:00Z",
    }),
  ]);

  const opened = [];
  const marked = [];
  const consoleCalls = [];
  const origLog = console.log;
  const origInfo = console.info;
  console.log = (...args) => consoleCalls.push(args);
  console.info = (...args) => consoleCalls.push(args);

  const prevDoc = globalThis.document;
  const prevWin = globalThis.window;
  globalThis.document = { title: "Recourse" };
  globalThis.window = { location: { href: "https://app.recourse.invalid/" } };

  let renderer;
  try {
    await TestRenderer.act(async () => {
      renderer = TestRenderer.create(
        React.createElement(NotificationsPanel, {
          notifications: items,
          unreadCount: 1,
          loading: false,
          error: null,
          onRefresh: () => {},
          onMarkRead: (id) => marked.push(id),
          onOpenNotice: (n) => opened.push(n),
        }),
      );
    });

    const text = JSON.stringify(renderer.toJSON());
    assert.match(text, /Disclosure consent/);
    assert.match(text, /Exact disclosure consent required/);
    assert.match(text, /never consent, authority, approval, delivery, engagement/);
    assert.equal(text.includes("mat_opaque_42"), false);

    const btnText = (b) => b.children.filter((c) => typeof c === "string").join("");
    const buttons = renderer.root.findAllByType("button");
    const markBtn = buttons.find((b) => btnText(b).includes("Mark as read"));
    const openBtn = buttons.find((b) => btnText(b).includes("Open"));
    assert.ok(markBtn);
    assert.ok(openBtn);

    await TestRenderer.act(async () => {
      markBtn.props.onClick();
      openBtn.props.onClick();
    });

    assert.deepEqual(marked, ["n_open"]);
    assert.equal(opened.length, 1);
    assert.equal(opened[0].matterId, "mat_opaque_42");
    assert.equal(opened[0].taskId, "task_opaque_7");
    assert.equal(globalThis.document.title, "Recourse");
    assert.equal(globalThis.window.location.href, "https://app.recourse.invalid/");
    assert.deepEqual(consoleCalls, []);
  } finally {
    if (renderer) await TestRenderer.act(async () => renderer.unmount());
    console.log = origLog;
    console.info = origInfo;
    globalThis.document = prevDoc;
    globalThis.window = prevWin;
  }
});

test("polling runs only while the window is visible", async () => {
  let calls = 0;
  const listeners = new Set();
  const prevDoc = globalThis.document;
  globalThis.document = {
    visibilityState: "visible",
    addEventListener: (_evt, fn) => listeners.add(fn),
    removeEventListener: (_evt, fn) => listeners.delete(fn),
  };

  const api = {
    listNotifications: async () => {
      calls++;
      return { notifications: [], unread_count: 0 };
    },
    markNotificationRead: async () => {
      throw new Error("unused");
    },
  };
  const { useNotifications } = loadNotificationsHook(api);
  function Harness() {
    useNotifications(10);
    return null;
  }

  let renderer;
  try {
    await TestRenderer.act(async () => {
      renderer = TestRenderer.create(React.createElement(Harness));
    });
    await TestRenderer.act(async () => {
      await pause(30);
    });
    assert.ok(calls >= 2, `expected visible polling, got ${calls}`);

    // Hide tab -> polling stops.
    globalThis.document.visibilityState = "hidden";
    await TestRenderer.act(async () => {
      for (const fn of listeners) fn();
    });
    const pausedCount = calls;
    await TestRenderer.act(async () => {
      await pause(35);
    });
    assert.equal(calls, pausedCount);
  } finally {
    if (renderer) await TestRenderer.act(async () => renderer.unmount());
    globalThis.document = prevDoc;
  }
});
