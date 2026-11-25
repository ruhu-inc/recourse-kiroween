import assert from "node:assert/strict";
import test from "node:test";
import { loadSource } from "./load-source.mjs";

function storage() {
  const data = new Map();
  return {
    getItem: (k) => (data.has(k) ? data.get(k) : null),
    setItem: (k, v) => data.set(k, String(v)),
    removeItem: (k) => data.delete(k),
  };
}

function withBrowser(fetchImpl, run) {
  const original = { window: globalThis.window, fetch: globalThis.fetch };
  globalThis.window = { localStorage: storage() };
  globalThis.fetch = fetchImpl;
  return Promise.resolve(run()).finally(() => {
    globalThis.window = original.window;
    globalThis.fetch = original.fetch;
  });
}

test("a guest session starts once, on first use, and is kept on this device", async () => {
  const calls = [];
  await withBrowser(async (path, options) => {
    calls.push([options?.method ?? "GET", path]);
    return { ok: true, status: 201, json: async () => ({ token: "g-1", expires_at: "2999-01-01T00:00:00Z", free_replies: 3 }) };
  }, async () => {
    const guest = loadSource("../src/lib/guest.ts");
    assert.equal(guest.currentGuest(), null, "nothing until the visitor sends something");
    const [a, b] = await Promise.all([guest.guestToken(), guest.guestToken()]);
    assert.equal(a, "g-1");
    assert.equal(b, "g-1");
    assert.deepEqual(calls, [["POST", "/v1/guest/sessions"]], "two callers share one start");
    assert.equal(guest.currentGuest().token, "g-1");
    guest.forgetGuest();
    assert.equal(guest.currentGuest(), null);
  });
});

test("an expired guest session is dropped", async () => {
  await withBrowser(async () => { throw new Error("no network"); }, async () => {
    window.localStorage.setItem("recourse.guest",
      JSON.stringify({ token: "old", expires_at: "2000-01-01T00:00:00Z", free_replies: 3 }));
    const guest = loadSource("../src/lib/guest.ts");
    assert.equal(guest.currentGuest(), null);
    assert.equal(window.localStorage.getItem("recourse.guest"), null);
  });
});

test("guest chat switched off or a busy network turns into a request to sign in", async () => {
  for (const status of [404, 429]) {
    await withBrowser(async () => ({ ok: false, status, json: async () => ({ code: "x", message: "nope" }) }), async () => {
      const guest = loadSource("../src/lib/guest.ts");
      const api = loadSource("../src/lib/api.ts");
      const error = await guest.startGuest().catch((e) => e);
      assert.equal(error.code, "sign_in_required");
      assert.equal(error.reason, "account_needed");
      assert.equal(error.status, status);
      assert.equal(api.isSignInRequired(error), true);
    });
  }
});

test("API errors carry the server's code and reason, flat or under detail", async () => {
  const api = loadSource("../src/lib/api.ts");
  api.setTokenProvider(async () => "t");
  for (const body of [
    { code: "sign_in_required", reason: "free_replies_used", message: "Sign in to keep going." },
    { detail: { code: "sign_in_required", reason: "free_replies_used", message: "Sign in to keep going." } },
  ]) {
    await withBrowser(async () => ({ ok: false, status: 403, json: async () => body }), async () => {
      const error = await api.req("POST", "/v1/inquiries/m/messages", {}).catch((e) => e);
      assert.equal(error.status, 403);
      assert.equal(error.code, "sign_in_required");
      assert.equal(error.reason, "free_replies_used");
      assert.equal(error.message, "Sign in to keep going.");
      assert.equal(api.isSignInRequired(error), true);
    });
  }
});
