import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MessageContent } from "./load-message-content.mjs";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const { MatterTimeline } = loadSource("../src/components/MatterTimeline.tsx", (id) =>
  id === "./MessageContent" ? { MessageContent } : require(id));
const render = (text) => renderToStaticMarkup(React.createElement(MessageContent, { text }));

test("assistant Markdown renders headings, emphasis, lists, quotes, code and tables", () => {
  const html = render("### Next steps\n\nReview **the contract** and *receipts*.\n\n"
    + "1. Gather records\n2. Prepare a summary\n\n- Ask questions\n\n> A source quote\n\n"
    + "Use `reference_id`.\n\n```text\nA literal **code sample**\n```\n\n"
    + "| Fact | Value |\n| --- | --- |\n| Status | Pending |\n\n~~Old note~~");
  for (const tag of ["h3", "strong", "em", "ol", "ul", "blockquote", "pre", "code", "table", "th", "td", "del"]) {
    assert.match(html, new RegExp(`<${tag}[ >]`));
  }
  assert.doesNotMatch(html, /### Next steps|\*\*the contract\*\*/);
  assert.match(html, /A literal \*\*code sample\*\*/);
  assert.match(html, /class="message-table"/);
});

test("untrusted Markdown cannot render HTML, scripts, remote images or unsafe links", () => {
  const html = render('<script>alert("script")</script>\n\n'
    + '<img src="https://tracker.example/pixel" onerror="alert(1)">\n\n'
    + '![Tracking image](https://tracker.example/image.png)\n\n'
    + '[Execute](javascript:alert%281%29) [Data](data:text/html,unsafe) '
    + '[File](file:///private/file) [Relative](/v1/private) [Protocol relative](//tracker.example)');
  assert.doesNotMatch(html, /<script|<img|onerror=|javascript:|data:text|file:\/|href=|tracker\.example/);
  assert.match(html, /Execute/);
  assert.match(html, /Relative/);
});

test("web citations are clickable without sending a referrer or granting opener access", () => {
  const html = render('[Source](https://example.org/law?q=1) [Section](#notes) '
    + '[Credential URL](https://name:password@example.org)');
  assert.match(html, /href="https:\/\/example.org\/law\?q=1" target="_blank" rel="noopener noreferrer"/);
  assert.match(html, /href="#notes"/);
  assert.doesNotMatch(html, /name:password/);
});

test("formatting assistant and peer replies preserves attribution and literal human messages", () => {
  const html = renderToStaticMarkup(React.createElement(MatterTimeline, { items: [
    { kind: "user", text: "### User's literal wording\n**unchanged**" },
    { kind: "agent", text: "### Preparation\n\n**Gather records.**" },
    { kind: "peer", text: "**Office hours**", sender: "Practice assistant",
      ownerDisplayName: "Example Practice", agentType: "firm", provenance: "human_reviewed" },
    { kind: "peer", text: "**A human's literal reply**", sender: "Practice assistant",
      ownerDisplayName: "Example Practice", agentType: "firm", provenance: "human_authored",
      authorDisplayName: "Reviewer" },
    { kind: "system", text: "**A literal system event**" },
  ] }));
  assert.match(html, /<h3>Preparation<\/h3>/);
  assert.match(html, /<strong>Office hours<\/strong>/);
  assert.match(html, /AI agent for Example Practice/);
  assert.match(html, /reviewed by a lawyer before sending/);
  // One label for a firm member's own reply: whose it is and that a person wrote it.
  assert.match(html, /Reply from Example Practice \(a person\)/);
  assert.doesNotMatch(html, /written by a lawyer/);
  assert.match(html, /### User&#x27;s literal wording\n\*\*unchanged\*\*/);
  assert.match(html, /\*\*A human&#x27;s literal reply\*\*/);
  assert.match(html, /\*\*A literal system event\*\*/);
});
