// The app's addresses, shared by the web app and the mobile apps' links.
import test from "node:test";
import assert from "node:assert/strict";
import { loadSource } from "./load-source.mjs";

const { parseRoute, routePath, PRACTICE_TABS } = loadSource("../src/lib/routes.ts");

test("every route survives a round trip through its path", () => {
  const routes = [
    { name: "home" },
    { name: "matter", matterId: "inq_01HX9" },
    { name: "lawyers" },
    { name: "notifications" },
    { name: "memory" },
    { name: "usage" },
    { name: "account" },
    { name: "operator" },
    { name: "invite", inviteId: "inv-42" },
    ...PRACTICE_TABS.map((tab) => ({ name: "practice", tab })),
  ];
  for (const route of routes) assert.deepEqual(parseRoute(routePath(route)), route, routePath(route));
});

test("paths read the way people would type them", () => {
  assert.equal(routePath({ name: "matter", matterId: "abc" }), "/m/abc");
  assert.equal(routePath({ name: "practice", tab: "inbox" }), "/practice");
  assert.equal(routePath({ name: "practice", tab: "legal_agents" }), "/practice/legal-agents");
  assert.deepEqual(parseRoute("/lawyers/"), { name: "lawyers" });
  // The private handle has its own address; the older /account still opens it.
  assert.equal(routePath({ name: "account" }), "/handle");
  assert.deepEqual(parseRoute("/account"), { name: "account" });
  assert.deepEqual(parseRoute("/"), { name: "home" });
});

test("anything else is not one of the app's pages", () => {
  for (const path of ["/preview.html", "/m", "/m/a/b", "/m/has space", "/m/%E0%A4%A", "/practice/nope",
    "/@hale-okafor", "/v1/inquiries", "/privacy-policy/x", "/m/" + "x".repeat(129)]) {
    assert.equal(parseRoute(path), null, path);
  }
});
