import assert from "node:assert/strict";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const { InvitationPrompt } = loadSource("../src/components/InvitationPrompt.tsx");

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  return node.children ? textOf(node.children) : "";
}
const invite = (id, firm) => ({ id, firm_name: firm, invited_by: "Amara Okafor", permissions: ["review"], role: "Reviewer", expires_at: "2026-12-08T00:00:00Z" });
const button = (r, name) => r.root.findAll((n) => n.type === "button" && textOf(n.children).startsWith(name))[0];

test("an invitation for this account can be accepted, and the linked one comes first", async () => {
  const accepted = []; const joined = [];
  const client = {
    myInvitations: async () => ({ email_verified: true, invitations: [invite("a", "First LLP"), invite("b", "Hale & Okafor LLP")] }),
    acceptInvitation: async (id) => { accepted.push(id); return { organisation_id: "o", firm_name: "Hale & Okafor LLP", already_member: false }; },
  };
  let r;
  await act(async () => { r = TestRenderer.create(React.createElement(InvitationPrompt, { linkedId: "b", onJoined: (f) => joined.push(f), client })); });
  const text = textOf(r.toJSON());
  assert.ok(text.indexOf("Hale & Okafor LLP") < text.indexOf("First LLP"));
  assert.match(text, /Amara Okafor invited you to join Hale & Okafor LLP/);
  await act(async () => { await button(r, "Accept Invitation").props.onClick(); });
  assert.deepEqual(accepted, ["b"]);
  assert.deepEqual(joined, ["Hale & Okafor LLP"]);
  assert.doesNotMatch(textOf(r.toJSON()), /join Hale & Okafor LLP/);
  r.unmount();
});

test("a link that this account can't use says why without naming who it was for", async () => {
  const client = {
    myInvitations: async () => ({ email_verified: false, invitations: [] }),
    acceptInvitation: async () => { throw new Error("should not be called"); },
  };
  let r;
  await act(async () => { r = TestRenderer.create(React.createElement(InvitationPrompt, { linkedId: "zzz", onJoined() {}, client })); });
  assert.match(textOf(r.toJSON()), /can't be accepted with this account/);
  assert.match(textOf(r.toJSON()), /doesn't have a verified email/);
  await act(async () => { button(r, "Dismiss").props.onClick(); });
  assert.equal(r.toJSON(), null);
  r.unmount();
});

test("nothing shows when there are no invitations and no link", async () => {
  let r;
  await act(async () => { r = TestRenderer.create(React.createElement(InvitationPrompt, { onJoined() {},
    client: { myInvitations: async () => ({ email_verified: true, invitations: [] }), acceptInvitation: async () => ({}) } })); });
  assert.equal(r.toJSON(), null);
  r.unmount();
});
