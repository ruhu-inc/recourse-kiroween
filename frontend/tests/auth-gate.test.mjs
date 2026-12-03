import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);

test("initial child requests have the Firebase token, including strict mode", async () => {
  const api = loadSource("../src/lib/api.ts");
  let auth = { isLoaded: false, isSignedIn: false, getToken: async () => "first-token", user: null, signOut: async () => {} };
  const guestStub = {
    currentGuest: () => null, forgetGuest() {}, guestStatus: async () => ({}),
    guestToken: async () => "guest-token", claimGuest: async () => ({ outcome: "expired" }),
    guestWords: async () => "",
  };
  const { AuthGate } = loadSource("../src/AuthGate.tsx", (id) => {
    if (id === "./lib/firebaseAuth") return { useFirebaseAuth: () => auth, FirebaseAuthModal: () => null, wasSignedIn: () => false };
    if (id === "./lib/api") return api;
    if (id === "./lib/guest") return guestStub;
    return require(id);
  });
  const requests = [];
  const results = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (path, options) => {
    requests.push({ path, authorization: options.headers.Authorization });
    assert.equal(options.cache, "no-store");
    return { ok: true, json: async () => ({ agent_id: "personal-agent" }) };
  };
  function Child() {
    React.useEffect(() => {
      api.api.myAgent().then((r) => results.push(r), (e) => results.push(e));
    }, []);
    return null;
  }
  const tree = () => React.createElement(React.StrictMode, null,
    React.createElement(AuthGate, null, React.createElement(Child)));
  let renderer;
  try {
    await TestRenderer.act(async () => { renderer = TestRenderer.create(tree()); });
    assert.equal(requests.length, 0);
    auth = { ...auth, isLoaded: true, isSignedIn: true };
    await TestRenderer.act(async () => { renderer.update(tree()); });
    assert.deepEqual(results, [{ agent_id: "personal-agent" }]);
    assert.equal(requests[0].authorization, "Bearer first-token");

    auth = { ...auth, getToken: async () => "refreshed-token" };
    await TestRenderer.act(async () => { renderer.update(tree()); });
    await api.api.myAgent();
    assert.equal(requests.at(-1).authorization, "Bearer refreshed-token");

    // Signed out, the visitor is a guest: requests carry the guest token.
    auth = { ...auth, isSignedIn: false };
    await TestRenderer.act(async () => { renderer.update(tree()); });
    await api.api.myAgent();
    assert.equal(requests.at(-1).authorization, "Bearer guest-token");
  } finally {
    if (renderer) await TestRenderer.act(async () => renderer.unmount());
    globalThis.fetch = originalFetch;
  }
});


function gateWith({ auth, guest }) {
  const api = loadSource("../src/lib/api.ts");
  const ctx = loadSource("../src/lib/guestContext.ts");
  const { AuthGate } = loadSource("../src/AuthGate.tsx", (id) => {
    if (id === "./lib/firebaseAuth") return { useFirebaseAuth: () => ({ user: null, signOut: async () => {}, ...auth }), FirebaseAuthModal: () => null, wasSignedIn: () => false };
    if (id === "./lib/api") return api;
    if (id === "./lib/guest") return guest;
    if (id === "./lib/guestContext") return ctx;
    return require(id);
  });
  return { AuthGate, ctx, api };
}

test("signing in with a guest chat on this device hands it to the account before the app loads", async () => {
  const calls = [];
  let stored = { token: "g-1", expires_at: "2999-01-01T00:00:00Z", free_replies: 3 };
  const guest = {
    currentGuest: () => stored, forgetGuest: () => { calls.push("forget"); stored = null; },
    guestStatus: async () => ({}), guestToken: async () => "g-1",
    claimGuest: async (token) => { calls.push(["claim", token]); return { outcome: "adopted", matter_ids: ["m-9"] }; },
    guestWords: async () => "",
  };
  const { AuthGate, ctx } = gateWith({ auth: { isLoaded: true, isSignedIn: true, getToken: async () => "t" }, guest });
  const seen = [];
  function Child() {
    const handoff = React.useContext(ctx.HandoffContext);
    const mode = React.useContext(ctx.GuestContext);
    seen.push({ handoff, guest: mode.active });
    return null;
  }
  let renderer;
  await TestRenderer.act(async () => {
    renderer = TestRenderer.create(React.createElement(AuthGate, null, React.createElement(Child)));
  });
  assert.deepEqual(calls, [["claim", "g-1"], "forget"]);
  // The app only mounts once the hand-off is known, and opens the moved chat.
  assert.ok(seen.length > 0);
  assert.ok(seen.every((s) => s.handoff.openMatterId === "m-9" && s.guest === false));
  await TestRenderer.act(async () => renderer.unmount());
});

test("an existing account that can't take the guest chat gets the visitor's words back", async () => {
  let stored = { token: "g-2", expires_at: "2999-01-01T00:00:00Z", free_replies: 3 };
  const guest = {
    currentGuest: () => stored, forgetGuest: () => { stored = null; },
    guestStatus: async () => ({}), guestToken: async () => "g-2",
    claimGuest: async () => ({ outcome: "not_claimable" }),
    guestWords: async (token) => (token === "g-2" ? "My landlord kept my deposit." : ""),
  };
  const { AuthGate, ctx } = gateWith({ auth: { isLoaded: true, isSignedIn: true, getToken: async () => "t" }, guest });
  let handoff = null;
  function Child() { handoff = React.useContext(ctx.HandoffContext); return null; }
  let renderer;
  await TestRenderer.act(async () => {
    renderer = TestRenderer.create(React.createElement(AuthGate, null, React.createElement(Child)));
  });
  assert.deepEqual(handoff, { openMatterId: null, draft: "My landlord kept my deposit." });
  await TestRenderer.act(async () => renderer.unmount());
});

test("a signed-out visitor arriving from an invitation or for a practice is asked to sign in, and why", async () => {
  const guest = {
    currentGuest: () => null, forgetGuest() {}, guestStatus: async () => ({}),
    guestToken: async () => "g", claimGuest: async () => ({ outcome: "expired" }), guestWords: async () => "",
  };
  const original = globalThis.window, originalDoc = globalThis.document;
  globalThis.window = { location: { search: "?start=practice", href: "http://x/?start=practice" } };
  globalThis.document = { activeElement: null };
  try {
    const { AuthGate } = gateWith({ auth: { isLoaded: true, isSignedIn: false, getToken: async () => null }, guest });
    let renderer;
    await TestRenderer.act(async () => {
      renderer = TestRenderer.create(React.createElement(AuthGate, null, React.createElement("p", null, "app")));
    });
    const dialog = renderer.root.findAll((n) => n.props?.role === "dialog");
    assert.equal(dialog.length, 1);
    const text = JSON.stringify(renderer.toJSON());
    assert.match(text, /Sign in to set up your practice/);
    await TestRenderer.act(async () => renderer.unmount());
  } finally {
    globalThis.window = original;
    globalThis.document = originalDoc;
  }
});

test("someone who was signed in sees the app's layout while their account is re-checked", async () => {
  const guestStub = {
    currentGuest: () => null, forgetGuest() {}, guestStatus: async () => ({}),
    guestToken: async () => "guest-token", claimGuest: async () => ({ outcome: "expired" }),
    guestWords: async () => "",
  };
  const render = async (was) => {
    const { AuthGate } = loadSource("../src/AuthGate.tsx", (id) => {
      if (id === "./lib/firebaseAuth") {
        return {
          useFirebaseAuth: () => ({ isLoaded: false, isSignedIn: false, user: null,
            getToken: async () => null, signOut: async () => {} }),
          FirebaseAuthModal: () => null, wasSignedIn: () => was,
        };
      }
      if (id === "./lib/guest") return guestStub;
      return require(id);
    });
    let renderer;
    await TestRenderer.act(async () => {
      renderer = TestRenderer.create(React.createElement(AuthGate, null, React.createElement("p")));
    });
    return renderer;
  };
  const returning = await render(true);
  assert.equal(returning.root.findAllByProps({ className: "app-shell-loading skeleton-delayed" }).length, 1);
  assert.equal(returning.root.findAllByProps({ className: "skeleton skeleton-shell" }).length, 1);
  const fresh = await render(false);
  assert.equal(fresh.root.findAllByProps({ className: "app-shell-loading skeleton-delayed" }).length, 0);
  assert.equal(fresh.root.findAllByProps({ className: "empty-state skeleton-delayed" }).length, 1);
});
