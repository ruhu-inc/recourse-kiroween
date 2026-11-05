import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";
import ts from "typescript";
import React from "react";
import TestRenderer from "react-test-renderer";

const require = createRequire(import.meta.url);

function loadSource(path, resolve = require) {
  const source = readFileSync(new URL(path, import.meta.url), "utf8");
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX },
  });
  const module = { exports: {} };
  new Function("require", "module", "exports", outputText)(resolve, module, module.exports);
  return module.exports;
}

test("initial child requests have the Clerk token, including strict mode", async () => {
  const api = loadSource("../src/lib/api.ts");
  let auth = { isLoaded: false, isSignedIn: false, getToken: async () => "first-token" };
  const { AuthGate } = loadSource("../src/AuthGate.tsx", (id) => {
    if (id === "@clerk/react") return { useAuth: () => auth, SignIn: () => null };
    if (id === "./lib/api") return api;
    return require(id);
  });
  const requests = [];
  const results = [];
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (path, options) => {
    requests.push({ path, authorization: options.headers.Authorization });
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

    auth = { ...auth, isSignedIn: false };
    await TestRenderer.act(async () => { renderer.update(tree()); });
    await assert.rejects(api.api.myAgent(), /no token provider registered/);
    assert.equal(requests.length, 2);
  } finally {
    if (renderer) await TestRenderer.act(async () => renderer.unmount());
    globalThis.fetch = originalFetch;
  }
});
