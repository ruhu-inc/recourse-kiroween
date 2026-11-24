import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MessageContent } from "./load-message-content.mjs";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const { answerSources } = loadSource("../src/lib/sources.ts");
const { MatterTimeline } = loadSource("../src/components/MatterTimeline.tsx", (id) =>
  id === "./MessageContent" ? { MessageContent } : id === "../lib/sources" ? { answerSources } : require(id));
const { Composer, ComposerChip } = loadSource("../src/components/Composer.tsx");

test("an answer's sources are its web links, once each, never credentials or in-page links", () => {
  const sources = answerSources(
    "See [GOV.UK — **Deposits**](https://www.gov.uk/tenancy-deposit-protection) and "
    + "[the Act](https://www.legislation.gov.uk/ukpga/2004/34/section/214). Again: "
    + "[GOV.UK](https://www.gov.uk/tenancy-deposit-protection) [Notes](#notes) "
    + "[Login](https://user:pw@example.org) [Script](javascript:alert(1))");
  assert.deepEqual(sources, [
    { url: "https://www.gov.uk/tenancy-deposit-protection", title: "GOV.UK — Deposits", site: "gov.uk" },
    { url: "https://www.legislation.gov.uk/ukpga/2004/34/section/214", title: "the Act", site: "legislation.gov.uk" },
  ]);
  assert.deepEqual(answerSources("No links here."), []);
});

test("answers have no bubble: a header line, the text, and a sources button when links are cited", () => {
  const html = renderToStaticMarkup(React.createElement(MatterTimeline, {
    agentName: "Ada",
    items: [
      { kind: "user", text: "My deposit?" },
      { kind: "agent", text: "Check the scheme. Source: [GOV.UK](https://www.gov.uk/deposits)" },
      { kind: "agent", text: "Nothing cited." },
      { kind: "peer", text: "We can help.", sender: "Oak Desk", ownerDisplayName: "Oak LLP",
        agentType: "firm", provenance: "automated_under_policy", replyScope: "scheduling" },
    ],
  }));
  assert.match(html, /class="msg msg-user"/);
  assert.equal((html.match(/class="msg-row answer-row"/g) ?? []).length, 2);
  assert.match(html, /<span class="answer-name">Ada<\/span>/);
  // One sources button, for the one answer that cites a page; the list opens on demand.
  assert.equal((html.match(/class="source-toggle"/g) ?? []).length, 1);
  assert.match(html, /aria-expanded="false"[^>]*>.*1 source/);
  assert.doesNotMatch(html, /class="answer-sources"/);
  // A firm's reply still says it is an AI agent and whose, with its tags.
  assert.match(html, /answer-row answer-peer/);
  assert.match(html, /AI agent for Oak LLP/);
  assert.match(html, /automated under the firm&#x27;s policy/);
  assert.match(html, /Scheduling/);
});

test("the composer is one card: field on top, then attach, context chips and send", () => {
  const html = renderToStaticMarkup(React.createElement(Composer, {
    value: "", onChange() {}, onSend() {}, onAttach() {},
    label: "Message your agent", placeholder: "Message Ada…", hint: "Ada can make mistakes.",
    tools: React.createElement(ComposerChip, { title: "Only you and Ada see this chat." }, "Private"),
  }));
  const field = html.indexOf("composer-input"), toolbar = html.indexOf("composer-toolbar");
  assert.ok(field > 0 && toolbar > field, "toolbar sits under the field");
  assert.ok(html.indexOf("Attach a document") < html.indexOf("composer-chip"));
  assert.ok(html.indexOf("composer-chip") < html.indexOf('aria-label="Send"'));
  // Keyboard help is still announced, though no longer printed under the box.
  assert.match(html, /Enter sends\. Shift and Enter starts a new line\./);
  assert.match(html, /aria-describedby="[^"]+ [^"]+"/);
  assert.match(html, /<span class="composer-chip" title="Only you and Ada see this chat.">Private<\/span>/);
});

test("labels use Title Case: small words stay lowercase, acronyms and handles are kept", () => {
  const { titleCase } = loadSource("../src/lib/titleCase.ts");
  assert.equal(titleCase("Confirmed facts to share"), "Confirmed Facts to Share");
  assert.equal(titleCase("What happens when you confirm"), "What Happens When You Confirm");
  assert.equal(titleCase("Date of birth"), "Date of Birth");
  assert.equal(titleCase("ID number"), "ID Number");
  assert.equal(titleCase("Non-binding research adapters"), "Non-Binding Research Adapters");
  assert.equal(titleCase("Operate intake (reserved)"), "Operate Intake (reserved)");
  assert.equal(titleCase("of mice and men"), "Of Mice and Men");
  assert.equal(titleCase("what it is for"), "What It Is For");
});

test("each cited link carries a numbered marker that matches the sources list", () => {
  const html = renderToStaticMarkup(React.createElement(MatterTimeline, {
    agentName: "Ada",
    items: [{ kind: "agent", text: "Protect it within 30 days ([GOV.UK](https://www.gov.uk/deposits)). "
      + "The Act says so ([s.213](https://www.legislation.gov.uk/ukpga/2004/34/section/213)). "
      + "Again [GOV.UK](https://www.gov.uk/deposits). [Notes](#notes)" }],
  }));
  const markers = Array.from(html.matchAll(/<button type="button" class="cite-marker" aria-label="Source (\d)"[^>]*>(\d)<\/button>/g));
  // One marker per cited link, numbered by source (a repeated source keeps its number).
  assert.deepEqual(markers.map((m) => [m[1], m[2]]), [["1", "1"], ["2", "2"], ["1", "1"]]);
  // In-page links are not sources and get no marker.
  assert.match(html, /href="#notes">Notes<\/a>(?!<button)/);
  assert.match(html, /2 sources/);
});
