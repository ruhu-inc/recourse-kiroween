import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);

class FakeApiError extends Error {
  constructor(status, message = "API error") {
    super(message);
    this.status = status;
  }
}

function loadGroundedResearchApi(reqStub = async () => ({})) {
  return loadSource("../src/lib/groundedResearchApi.ts", (id) =>
    id === "./api" ? { req: reqStub, ApiError: FakeApiError } : require(id),
  );
}

function loadReferralsApi(reqStub = async () => ({})) {
  return loadSource("../src/lib/referralsApi.ts", (id) =>
    id === "./api" ? { req: reqStub, ApiError: FakeApiError } : require(id),
  );
}

const SAMPLE_HASH =
  "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90";
const MATTER_ID = "11111111111111111111111111111111";
const PROFILE_A = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const PROFILE_B = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";

function findButton(view, text) {
  return view.root.findAllByType("button").find((node) => {
    const joined = node.findAll((el) => typeof el === "string" || typeof el.children?.[0] === "string")
      .map((el) => (typeof el === "string" ? el : el.children.filter((c) => typeof c === "string").join("")))
      .join("");
    return joined.includes(text);
  });
}

/* ============================================================================
   1. URL Sanitization
   ============================================================================ */

test("safeExternalUrl accepts valid https and http legal authority URLs", () => {
  const { safeExternalUrl } = loadGroundedResearchApi();
  assert.equal(
    safeExternalUrl("https://eur-lex.europa.eu/eli/reg/2016/679/oj"),
    "https://eur-lex.europa.eu/eli/reg/2016/679/oj",
  );
  assert.equal(
    safeExternalUrl("  http://www.legislation.gov.uk/ukpga/2015/15/contents  "),
    "http://www.legislation.gov.uk/ukpga/2015/15/contents",
  );
  assert.equal(
    safeExternalUrl("https://www.ecfr.gov/current/title-29/chapter-V"),
    "https://www.ecfr.gov/current/title-29/chapter-V",
  );
});

test("safeExternalUrl rejects javascript, data, file, protocol-relative, and credential URLs", () => {
  const { safeExternalUrl } = loadGroundedResearchApi();
  const unsafeUrls = [
    "javascript:alert(1)",
    "JAVASCRIPT:alert(1)",
    "  javascript:void(0)  ",
    "java\tscript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "vbscript:msgbox(1)",
    "file:///etc/passwd",
    "ftp://example.com/file.pdf",
    "mailto:counsel@example.com",
    "//evil.example.com/phish",
    "/v1/internal/endpoint",
    "https://user:secret@example.com/path",
    "https://example.com/\nnewline",
    "",
    "   ",
    null,
    undefined,
  ];
  for (const url of unsafeUrls) {
    assert.equal(safeExternalUrl(url), null, `Expected rejection for: ${String(url)}`);
  }
});

/* ============================================================================
   2. Provenance Separation & Formatting
   ============================================================================ */

test("provenanceLabel maps official corpus, public API, and web grounded distinctly", () => {
  const { provenanceLabel, provenanceTone } = loadGroundedResearchApi();
  assert.equal(provenanceLabel("public_api"), "Public API");
  assert.equal(provenanceLabel("web_grounded"), "Web grounded");
  assert.equal(provenanceLabel("open_alvary_official"), "Official corpus");
  assert.equal(provenanceTone("open_alvary_official"), "official");
  assert.equal(provenanceTone("public_api"), "public-api");
  assert.equal(provenanceTone("web_grounded"), "web-grounded");
});

test("verified_official_corpus stays strictly separate from public_api and web_grounded", () => {
  const { isVerifiedOfficialCorpus, separateHitsByProvenance } =
    loadGroundedResearchApi();

  const officialHit = {
    source_api: "open_alvary",
    jurisdiction: "EU",
    title: "GDPR Art. 17",
    citation: "Regulation (EU) 2016/679 Art. 17",
    url: "https://eur-lex.europa.eu/eli/reg/2016/679/oj",
    snippet: "Right to erasure",
    provenance: "open_alvary_official",
    published_date: "2016-04-27",
    eli_uri: null,
    verified_official_corpus: true,
  };
  const publicHitFalselyMarked = {
    ...officialHit,
    source_api: "eur_lex",
    provenance: "public_api",
    verified_official_corpus: true, // even if malformed payload sets true
  };
  const webHitFalselyMarked = {
    ...officialHit,
    source_api: "google_search_grounding",
    provenance: "web_grounded",
    verified_official_corpus: true,
  };
  const unverifiedOfficial = {
    ...officialHit,
    verified_official_corpus: false,
  };

  assert.equal(isVerifiedOfficialCorpus(officialHit), true);
  assert.equal(isVerifiedOfficialCorpus(publicHitFalselyMarked), false);
  assert.equal(isVerifiedOfficialCorpus(webHitFalselyMarked), false);
  assert.equal(isVerifiedOfficialCorpus(unverifiedOfficial), false);

  const grouped = separateHitsByProvenance([
    officialHit,
    publicHitFalselyMarked,
    webHitFalselyMarked,
  ]);
  assert.equal(grouped.official.length, 1);
  assert.equal(grouped.publicApi.length, 1);
  assert.equal(grouped.webGrounded.length, 1);
  assert.equal(grouped.official[0].provenance, "open_alvary_official");
  assert.equal(grouped.publicApi[0].provenance, "public_api");
  assert.equal(grouped.webGrounded[0].provenance, "web_grounded");
});

/* ============================================================================
   3. Redaction Display & Adapter Status Helpers
   ============================================================================ */

test("redaction display helpers humanize and deduplicate PII redaction codes", () => {
  const { formatRedactionCode, formatRedactions } = loadGroundedResearchApi();
  assert.equal(formatRedactionCode("party_name"), "Party name");
  assert.equal(formatRedactionCode("private_fact"), "Private matter fact");
  assert.equal(formatRedactionCode("email"), "Email address");
  assert.equal(formatRedactionCode("currency_amount"), "Monetary amount");
  assert.equal(formatRedactionCode("custom_token"), "Custom token");

  const formatted = formatRedactions([
    "party_name",
    "email",
    "party_name",
    " ",
    "currency_amount",
  ]);
  assert.deepEqual(formatted, [
    { code: "party_name", label: "Party name" },
    { code: "email", label: "Email address" },
    { code: "currency_amount", label: "Monetary amount" },
  ]);
});

test("adapter status and deadline formatting helpers produce honest labels", () => {
  const { formatAdapterStatus, formatAdapterKey, formatDeadlineDays } =
    loadGroundedResearchApi();

  assert.deepEqual(formatAdapterStatus("ok"), { label: "Active", tone: "ok" });
  assert.deepEqual(formatAdapterStatus("available"), {
    label: "Available",
    tone: "available",
  });
  assert.deepEqual(formatAdapterStatus("disabled"), {
    label: "Disabled",
    tone: "disabled",
  });
  assert.deepEqual(formatAdapterStatus("grounding_disabled"), {
    label: "Grounding off",
    tone: "disabled",
  });
  assert.deepEqual(formatAdapterStatus("unconfigured"), {
    label: "Not configured",
    tone: "warn",
  });
  assert.deepEqual(formatAdapterStatus("error"), {
    label: "Unavailable",
    tone: "error",
  });

  assert.equal(formatAdapterKey("google_search_grounding"), "Google Search Grounding");
  assert.equal(formatAdapterKey("google_search_grounding:US-CA"), "Web Grounding (US-CA)");
  assert.equal(formatAdapterKey("US-FED"), "US Federal");

  assert.equal(formatDeadlineDays(1), "1 day");
  assert.equal(formatDeadlineDays(21), "21 days");
  assert.equal(formatDeadlineDays(2190), "6 years (2,190 days)");
});

/* ============================================================================
   4. Referral Status, Hash, Reason Code & Fact Key Helpers
   ============================================================================ */

test("referral status helpers map all backend states and tones accurately", () => {
  const { referralStatusLabel, referralStatusTone, referralStatusMeta } =
    loadReferralsApi();

  assert.equal(referralStatusLabel("draft"), "Draft");
  assert.equal(referralStatusTone("draft"), "neutral");
  assert.equal(referralStatusMeta("draft").isTerminal, false);

  assert.equal(
    referralStatusLabel("awaiting_client_approval"),
    "Awaiting client approval",
  );
  assert.equal(referralStatusTone("awaiting_client_approval"), "warning");
  assert.equal(referralStatusMeta("awaiting_client_approval").isTerminal, false);

  assert.equal(referralStatusLabel("sent"), "Sent to receiving lawyer");
  assert.equal(referralStatusTone("sent"), "info");
  assert.equal(referralStatusMeta("sent").isTerminal, false);

  assert.equal(referralStatusLabel("accepted"), "Accepted");
  assert.equal(referralStatusTone("accepted"), "success");
  assert.equal(referralStatusMeta("accepted").isTerminal, true);

  assert.equal(referralStatusLabel("declined"), "Declined");
  assert.equal(referralStatusTone("declined"), "danger");
  assert.equal(referralStatusMeta("declined").isTerminal, true);

  assert.equal(referralStatusLabel("withdrawn"), "Withdrawn");
  assert.equal(referralStatusTone("withdrawn"), "neutral");
  assert.equal(referralStatusMeta("withdrawn").isTerminal, true);

  assert.equal(referralStatusLabel("expired"), "Expired");
  assert.equal(referralStatusTone("expired"), "danger");
  assert.equal(referralStatusMeta("expired").isTerminal, true);
});

test("shortHash, normalizeReasonCode, and parseFactKeysInput enforce strict formats", () => {
  const { shortHash, normalizeReasonCode, parseFactKeysInput } =
    loadReferralsApi();

  assert.equal(shortHash(SAMPLE_HASH), "a1b2c3d4…7e8f90");
  assert.equal(shortHash("short123"), "short123");
  assert.equal(shortHash(""), "—");
  assert.equal(shortHash(null), "—");

  assert.equal(
    normalizeReasonCode("Conflict of interest!", "declined_by_firm"),
    "conflict_of_interest",
  );
  assert.equal(
    normalizeReasonCode("123-invalid-start", "client_declined"),
    "client_declined",
  );
  assert.equal(normalizeReasonCode("   ", "withdrawn"), "withdrawn");

  assert.deepEqual(
    parseFactKeysInput("jurisdiction, move_out_date; jurisdiction\ninvalid key!, lease.term"),
    ["jurisdiction", "move_out_date", "invalid", "lease.term"],
  );
});

test("referralsApi sends exact backend contract payloads with operation_id", async () => {
  const calls = [];
  const mod = loadReferralsApi(async (method, path, body) => {
    calls.push({ method, path, body });
    return { id: "ref1" };
  });

  await mod.listReferrals({ role: "client", state: "awaiting_client_approval", limit: 25 });
  await mod.getReferral("ref1");
  await mod.createReferral({
    referring_profile_id: PROFILE_A,
    receiving_profile_id: PROFILE_B,
    matter_id: MATTER_ID,
    fact_keys: ["jurisdiction"],
    summary: "Security deposit dispute",
    reason: "Local tenancy specialist needed",
    save_as_draft: false,
  });
  await mod.clientApproveReferral("ref1", SAMPLE_HASH, 2);
  await mod.clientDeclineReferral("ref1", "Not ready", 2);
  await mod.decideReferral("ref1", "accept", {
    expectedRevision: 3,
    expectedHash: SAMPLE_HASH,
    reasonCode: "accepted_for_review",
  });
  await mod.withdrawReferral("ref1", "facts_changed", 3);

  assert.equal(calls[0].method, "GET");
  assert.equal(
    calls[0].path,
    "/v1/referrals?role=client&state=awaiting_client_approval&limit=25",
  );
  assert.equal(calls[1].path, "/v1/referrals/ref1");

  assert.equal(calls[2].method, "POST");
  assert.equal(calls[2].path, "/v1/referrals");
  assert.deepEqual(Object.keys(calls[2].body).sort(), [
    "fact_keys",
    "idempotency_key",
    "matter_id",
    "reason",
    "receiving_profile_id",
    "referring_profile_id",
    "save_as_draft",
    "summary",
  ]);
  assert.ok(calls[2].body.idempotency_key.length > 0);

  assert.equal(calls[3].path, "/v1/referrals/ref1/client-approve");
  assert.equal(calls[3].body.package_hash, SAMPLE_HASH);
  assert.equal(calls[3].body.expected_revision, 2);
  assert.ok(calls[3].body.operation_id.length > 0);

  assert.equal(calls[4].path, "/v1/referrals/ref1/client-decline");
  assert.equal(calls[4].body.reason_code, "not_ready");
  assert.equal(calls[4].body.expected_revision, 2);
  assert.ok(calls[4].body.operation_id.length > 0);

  assert.equal(calls[5].path, "/v1/referrals/ref1/decide");
  assert.equal(calls[5].body.decision, "accept");
  assert.equal(calls[5].body.expected_revision, 3);
  assert.equal(calls[5].body.expected_hash, SAMPLE_HASH);
  assert.equal(calls[5].body.reason_code, "accepted_for_review");

  assert.equal(calls[6].path, "/v1/referrals/ref1/withdraw");
  assert.equal(calls[6].body.reason_code, "facts_changed");
  assert.equal(calls[6].body.expected_revision, 3);
});

/* ============================================================================
   5. Component Integration Tests (GroundedResearchPanel & ReferralsPanel)
   ============================================================================ */

test("GroundedResearchPanel shows server grounding status, renders redactions, and omits unsafe links", async () => {
  const requests = [];
  const groundedApiStub = loadGroundedResearchApi(async (method, path, body) => {
    requests.push({ method, path, body });
    if (method === "GET" && path === "/v1/research/jurisdictions") {
      return {
        jurisdictions: ["EU", "US-FED", "US-CA", "US-NY", "UK"],
        public_api_jurisdictions: ["EU", "UK", "US-FED"],
        grounded_jurisdictions: [],
        eu_us_legal_adapters_enabled: true,
        web_grounding_enabled: false,
        provenance_classes: [],
        adapters: [],
        non_binding_notice: "Non-binding research pointers only.",
      };
    }
    return {
      matter_id: MATTER_ID,
      status: "completed",
      minimized_query: "California security deposit return deadline",
      redactions: ["party_name", "currency_amount"],
      jurisdictions: ["US-CA"],
      hits: [
        {
          source_api: "ecfr",
          jurisdiction: "US-FED",
          title: "Safe Federal Rule",
          citation: "29 CFR § 541.100",
          url: "https://www.ecfr.gov/current/title-29",
          snippet: "Federal regulatory snippet",
          provenance: "public_api",
          published_date: "2025-01-01",
          eli_uri: null,
          verified_official_corpus: false,
        },
        {
          source_api: "google_search_grounding",
          jurisdiction: "US-CA",
          title: "Malicious Link Hit",
          citation: "Cal. Civ. Code § 1950.5",
          url: "javascript:alert(1)",
          snippet: "Snippet whose URL must not render as an anchor",
          provenance: "web_grounded",
          published_date: null,
          eli_uri: null,
          verified_official_corpus: false,
        },
      ],
      deadline_hints: [
        {
          jurisdiction: "US-CA",
          rule_name: "CA 21-Day Security Deposit Return",
          deadline_days: 21,
          summary: "Return deposit within 21 calendar days.",
          severity: "high",
          statute_citation: "Cal. Civ. Code § 1950.5(g)",
          non_binding: true,
        },
      ],
      provenance_summary: { public_api: 1, web_grounded: 1 },
      adapter_statuses: { "US-FED": "ok", google_search_grounding: "disabled" },
      eu_us_legal_adapters_enabled: true,
      web_grounding_enabled: false,
      verified_official_corpus: false,
      non_binding_notice: "Non-binding research pointers only.",
    };
  });

  const { GroundedResearchPanel } = loadSource(
    "../src/components/GroundedResearchPanel.tsx",
    (id) => (id === "../lib/groundedResearchApi" ? groundedApiStub : require(id)),
  );

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(
      React.createElement(GroundedResearchPanel, {
        matterId: MATTER_ID,
        defaultJurisdiction: "US-CA",
        defaultTopic: "residential tenancy",
      }),
    );
  });

  try {
    const jsonBefore = JSON.stringify(view.toJSON());
    assert.match(jsonBefore, /Not available/);
    const checkbox = view.root.findByProps({ type: "checkbox" });
    assert.equal(checkbox.props.disabled, true);

    const textarea = view.root.findByType("textarea");
    await TestRenderer.act(async () => {
      textarea.props.onChange({
        target: { value: "Landlord John Doe withheld $2,500 California security deposit" },
      });
    });

    const form = view.root.findByType("form");
    await TestRenderer.act(async () => {
      await form.props.onSubmit({ preventDefault() {} });
    });

    assert.equal(requests.length, 2);
    assert.equal(requests[1].path, `/v1/matters/${MATTER_ID}/research/grounded`);
    assert.deepEqual(requests[1].body.jurisdictions, ["US-CA"]);
    assert.equal(requests[1].body.include_web_grounding, false);

    const jsonAfter = JSON.stringify(view.toJSON());
    assert.match(jsonAfter, /Non-binding research pointers only/);
    assert.match(jsonAfter, /California security deposit return deadline/);
    assert.match(jsonAfter, /Stripped:.*Party name/);
    assert.match(jsonAfter, /Stripped:.*Monetary amount/);
    assert.match(jsonAfter, /CA 21-Day Security Deposit Return/);
    assert.match(jsonAfter, /Unconfirmed non-binding hint/);
    assert.match(jsonAfter, /Public API/);
    assert.match(jsonAfter, /Web grounded/);

    const links = view.root.findAllByType("a");
    assert.equal(links.length, 1);
    assert.equal(links[0].props.href, "https://www.ecfr.gov/current/title-29");
    assert.equal(links[0].props.target, "_blank");
    assert.equal(links[0].props.rel, "noreferrer noopener");
    assert.doesNotMatch(jsonAfter, /javascript:alert/);
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("ClientReferralsPanel displays exact package hash and submits hash-bound approval", async () => {
  const calls = [];
  const baseReferral = {
    id: "ref-100",
    referring_profile_id: PROFILE_A,
    referring_display_name: "Alice Counsel",
    receiving_profile_id: PROFILE_B,
    receiving_display_name: "Bob Specialist",
    connection_id: "conn-1",
    matter_id: MATTER_ID,
    state: "awaiting_client_approval",
    revision: 2,
    package_hash: SAMPLE_HASH,
    approved_payload: {
      confirmed_fact_keys: ["jurisdiction", "move_out_date"],
      confirmed_facts: [
        { key: "jurisdiction", value: "US-CA" },
        { key: "move_out_date", value: "2026-09-01" },
      ],
      summary: "Deposit withheld beyond statutory 21 days.",
      reason: "California housing litigation specialist",
    },
    client_approved_at: null,
    sent_at: null,
    decided_at: null,
    decision_reason_code: null,
    withdrawn_at: null,
    expires_at: "2026-12-01T00:00:00Z",
    created_at: "2026-11-20T00:00:00Z",
    updated_at: "2026-11-20T00:00:00Z",
    viewer_role: "client",
    replayed: false,
    is_engagement: false,
  };

  const referralsApiStub = loadReferralsApi(async (method, path, body) => {
    calls.push({ method, path, body });
    if (method === "GET") {
      return {
        client_referrals: [baseReferral],
        outgoing_referrals: [],
        incoming_referrals: [],
        referrals: [baseReferral],
      };
    }
    return {
      ...baseReferral,
      state: "sent",
      revision: 3,
      client_approved_at: "2026-11-21T05:00:00Z",
      sent_at: "2026-11-21T05:00:00Z",
    };
  });

  const { ClientReferralsPanel } = loadSource(
    "../src/components/ReferralsPanel.tsx",
    (id) => {
      if (id === "../lib/referralsApi") return referralsApiStub;
      if (id === "../lib/api") return { api: {}, ApiError: FakeApiError };
      return require(id);
    },
  );

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(
      React.createElement(ClientReferralsPanel, { matterId: MATTER_ID }),
    );
  });

  try {
    const rendered = JSON.stringify(view.toJSON());
    assert.match(rendered, /Alice Counsel/);
    assert.match(rendered, /Bob Specialist/);
    assert.match(rendered, /a1b2c3d4…7e8f90/);
    assert.match(rendered, /2026-09-01/);

    const approveBtn = findButton(view, "Approve exact package");
    assert.ok(approveBtn);
    await TestRenderer.act(async () => {
      await approveBtn.props.onClick();
    });

    assert.equal(calls.length, 2);
    assert.equal(calls[1].path, "/v1/referrals/ref-100/client-approve");
    assert.equal(calls[1].body.package_hash, SAMPLE_HASH);
    assert.equal(calls[1].body.expected_revision, 2);
    assert.ok(calls[1].body.operation_id.length > 0);
    assert.match(JSON.stringify(view.toJSON()), /Sent to receiving lawyer/);
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("ProfessionalReferralsPanel drafts referral over accepted connection and decides incoming", async () => {
  const calls = [];
  const incomingReferral = {
    id: "ref-in-1",
    referring_profile_id: PROFILE_B,
    referring_display_name: "Bob Specialist",
    receiving_profile_id: PROFILE_A,
    receiving_display_name: "Alice Counsel",
    connection_id: "conn-1",
    matter_id: MATTER_ID,
    state: "sent",
    revision: 2,
    package_hash: SAMPLE_HASH,
    approved_payload: {
      confirmed_fact_keys: ["jurisdiction"],
      confirmed_facts: [{ key: "jurisdiction", value: "EU" }],
      summary: "Cross-border GDPR erasure claim",
      reason: "EU data protection specialist",
    },
    client_approved_at: "2026-11-21T04:00:00Z",
    sent_at: "2026-11-21T04:00:00Z",
    decided_at: null,
    decision_reason_code: null,
    withdrawn_at: null,
    expires_at: "2026-12-01T00:00:00Z",
    created_at: "2026-11-20T00:00:00Z",
    updated_at: "2026-11-21T04:00:00Z",
    viewer_role: "receiving_lawyer",
    replayed: false,
    is_engagement: false,
  };

  const referralsApiStub = loadReferralsApi(async (method, path, body) => {
    calls.push({ method, path, body });
    if (method === "GET" && path.includes("role=outgoing")) {
      return {
        client_referrals: [],
        outgoing_referrals: [],
        incoming_referrals: [],
        referrals: [],
      };
    }
    if (method === "GET" && path.includes("role=incoming")) {
      return {
        client_referrals: [],
        outgoing_referrals: [],
        incoming_referrals: [incomingReferral],
        referrals: [incomingReferral],
      };
    }
    if (method === "POST" && path === "/v1/referrals") {
      return {
        ...incomingReferral,
        id: "ref-out-new",
        referring_profile_id: PROFILE_A,
        receiving_profile_id: PROFILE_B,
        state: "awaiting_client_approval",
        revision: 1,
        client_approved_at: null,
        viewer_role: "referring_lawyer",
        approved_payload: {
          confirmed_fact_keys: body.fact_keys,
          summary: body.summary,
          reason: body.reason,
        },
      };
    }
    if (method === "POST" && path.endsWith("/decide")) {
      return {
        ...incomingReferral,
        state: "accepted",
        revision: 3,
        decision_reason_code: body.reason_code,
      };
    }
    return incomingReferral;
  });

  const apiStub = {
    connections: async () => ({
      connections: [
        {
          id: "conn-1",
          revision: 1,
          state: "accepted",
          peer_profile_id: PROFILE_B,
          peer_display_name: "Bob Specialist",
          direction: "outgoing",
          blocked_by_you: false,
          can_request: false,
          can_respond: false,
        },
      ],
      before: null,
    }),
  };

  const { ProfessionalReferralsPanel } = loadSource(
    "../src/components/ReferralsPanel.tsx",
    (id) => {
      if (id === "../lib/referralsApi") return referralsApiStub;
      if (id === "../lib/api") return { api: apiStub, ApiError: FakeApiError };
      return require(id);
    },
  );

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(
      React.createElement(ProfessionalReferralsPanel, { profileId: PROFILE_A }),
    );
  });

  try {
    // 1. Accept incoming client-approved referral
    const acceptBtn = findButton(view, "Accept referral");
    assert.ok(acceptBtn);
    await TestRenderer.act(async () => {
      await acceptBtn.props.onClick();
    });
    const decideCall = calls.find((c) => c.path === "/v1/referrals/ref-in-1/decide");
    assert.ok(decideCall);
    assert.equal(decideCall.body.decision, "accept");
    assert.equal(decideCall.body.expected_revision, 2);
    assert.equal(decideCall.body.expected_hash, SAMPLE_HASH);

    // 2. Draft a new referral over the accepted connection
    const inputs = view.root.findAllByType("input");
    const matterInput = inputs.find((el) => el.props.maxLength === 32);
    const reasonInput = inputs.find((el) => el.props.maxLength === 256);
    const keysInput = inputs.find(
      (el) => typeof el.props.placeholder === "string" && el.props.placeholder.includes("unpaid_wages"),
    );
    const summaryTextarea = view.root.findByType("textarea");

    await TestRenderer.act(async () => {
      matterInput.props.onChange({ target: { value: MATTER_ID } });
      reasonInput.props.onChange({ target: { value: "Specialized EU privacy counsel" } });
      summaryTextarea.props.onChange({ target: { value: "Client requests GDPR compliance referral." } });
      keysInput.props.onChange({ target: { value: "jurisdiction, claim_type" } });
    });

    const form = view.root.findByType("form");
    await TestRenderer.act(async () => {
      await form.props.onSubmit({ preventDefault() {} });
    });

    const createCall = calls.find((c) => c.method === "POST" && c.path === "/v1/referrals");
    assert.ok(createCall);
    assert.equal(createCall.body.referring_profile_id, PROFILE_A);
    assert.equal(createCall.body.receiving_profile_id, PROFILE_B);
    assert.equal(createCall.body.matter_id, MATTER_ID);
    assert.deepEqual(createCall.body.fact_keys, ["jurisdiction", "claim_type"]);
    assert.equal(createCall.body.save_as_draft, false);
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("referable matters: one GET, and labels built only from what the lawyer was shown", async () => {
  const calls = [];
  const lib = loadReferralsApi(async (method, path) => {
    calls.push({ method, path });
    return { matters: [] };
  });
  await lib.listReferableMatters(PROFILE_A);
  assert.deepEqual(calls, [
    { method: "GET", path: `/v1/referrals/referable-matters?referring_profile_id=${PROFILE_A}` },
  ]);

  const consult = lib.referableMatterLabel({
    matter_id: MATTER_ID.slice(0, 28) + "9f3a",
    sources: ["consultation"],
    last_activity_at: "2026-11-19T10:00:00Z",
    jurisdiction: "england_and_wales",
    topic: "tenancy_deposit",
    shared_fact_keys: [],
  }, "en-GB");
  assert.equal(consult, "Consultation: Tenancy deposit · England and Wales · 19 Nov · ref …9f3a");
  const bare = lib.referableMatterLabel({
    matter_id: MATTER_ID, sources: ["conversation"], last_activity_at: null,
    jurisdiction: null, topic: null, shared_fact_keys: [],
  });
  assert.equal(bare, "Conversation · ref …1111");
  // The full id never appears in a label.
  assert.equal(bare.includes(MATTER_ID), false);
});

test("ProfessionalReferralsPanel picks a matter and shared facts instead of typed ids", async () => {
  const calls = [];
  let matters = [
    {
      matter_id: MATTER_ID,
      sources: ["consultation"],
      last_activity_at: "2026-11-20T10:00:00Z",
      jurisdiction: null,
      topic: "employment_dispute",
      shared_fact_keys: ["jurisdiction", "termination_date"],
    },
    {
      matter_id: "22222222222222222222222222222222",
      sources: ["conversation"],
      last_activity_at: "2026-11-18T10:00:00Z",
      jurisdiction: null,
      topic: null,
      shared_fact_keys: [],
    },
  ];
  const referralsApiStub = loadReferralsApi(async (method, path, body) => {
    calls.push({ method, path, body });
    if (method === "GET" && path.startsWith("/v1/referrals/referable-matters")) return { matters };
    if (method === "GET") {
      return { client_referrals: [], outgoing_referrals: [], incoming_referrals: [], referrals: [] };
    }
    return {
      id: "ref-new", referring_profile_id: PROFILE_A, receiving_profile_id: PROFILE_B,
      matter_id: body.matter_id, state: "awaiting_client_approval", revision: 1,
      package_hash: SAMPLE_HASH, approved_payload: { confirmed_fact_keys: body.fact_keys,
        summary: body.summary, reason: body.reason },
      client_approved_at: null, sent_at: null, decided_at: null, decision_reason_code: null,
      withdrawn_at: null, expires_at: null, created_at: "2026-11-21T00:00:00Z",
      updated_at: "2026-11-21T00:00:00Z", viewer_role: "referring_lawyer", replayed: false,
      is_engagement: false,
    };
  });
  const apiStub = {
    connections: async () => ({
      connections: [{
        id: "conn-1", revision: 1, state: "accepted", peer_profile_id: PROFILE_B,
        peer_display_name: "Bob Specialist", direction: "outgoing", blocked_by_you: false,
        can_request: false, can_respond: false,
      }],
      before: null,
    }),
  };
  const { ProfessionalReferralsPanel } = loadSource("../src/components/ReferralsPanel.tsx", (id) => {
    if (id === "../lib/referralsApi") return referralsApiStub;
    if (id === "../lib/api") return { api: apiStub, ApiError: FakeApiError };
    return require(id);
  });
  const textOf = (node) =>
    typeof node === "string" ? node : (node?.children ?? []).map(textOf).join("");

  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(React.createElement(ProfessionalReferralsPanel, { profileId: PROFILE_A }));
  });
  try {
    // No 32-character text field: the matter is chosen from a list.
    assert.equal(view.root.findAllByType("input").some((el) => el.props.maxLength === 32), false);
    const selects = view.root.findAllByType("select");
    const matterSelect = selects.find((s) =>
      s.findAllByType("option").some((o) => o.props.value === MATTER_ID));
    assert.ok(matterSelect);
    assert.equal(matterSelect.props.value, "", "two matters: nothing is preselected");

    await TestRenderer.act(async () => {
      matterSelect.props.onChange({ target: { value: MATTER_ID } });
    });
    const factBoxes = view.root.findAllByProps({ className: "rf-fact-options" })[0]
      .findAllByType("input");
    assert.equal(factBoxes.length, 2);
    assert.ok(factBoxes.every((b) => b.props.checked === false), "nothing is shared by default");

    const termination = factBoxes[1];
    await TestRenderer.act(async () => {
      termination.props.onChange({ target: { checked: true } });
    });
    const inputs = view.root.findAllByType("input");
    const reasonInput = inputs.find((el) => el.props.maxLength === 256);
    const extra = inputs.find((el) => el.props["aria-label"] === "Other facts to request, by name");
    await TestRenderer.act(async () => {
      reasonInput.props.onChange({ target: { value: "Employment litigation specialist" } });
      view.root.findByType("textarea").props.onChange({ target: { value: "Dismissal claim." } });
      extra.props.onChange({ target: { value: "unpaid_wages, termination_date" } });
    });
    await TestRenderer.act(async () => {
      await view.root.findByType("form").props.onSubmit({ preventDefault() {} });
    });
    const create = calls.find((c) => c.method === "POST" && c.path === "/v1/referrals");
    assert.ok(create);
    assert.equal(create.body.matter_id, MATTER_ID);
    assert.deepEqual(create.body.fact_keys, ["termination_date", "unpaid_wages"]);
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }

  // With no referable matters the form explains why, and offers no field to type into.
  matters = [];
  await TestRenderer.act(async () => {
    view = TestRenderer.create(React.createElement(ProfessionalReferralsPanel, { profileId: PROFILE_A }));
  });
  try {
    assert.match(textOf(view.toJSON()), /No matters to refer yet/);
    assert.equal(view.root.findAllByType("input").some((el) => el.props.maxLength === 32), false);
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});

test("Referrals never stays on 'Loading the matters' when the practice refuses this account (manual test R1)", async () => {
  const referralsApiStub = loadReferralsApi(async () => {
    throw new FakeApiError(404, "Not found");
  });
  const apiStub = { connections: async () => { throw new FakeApiError(404, "Not found"); } };
  const { ProfessionalReferralsPanel } = loadSource("../src/components/ReferralsPanel.tsx", (id) => {
    if (id === "../lib/referralsApi") return referralsApiStub;
    if (id === "../lib/api") return { api: apiStub, ApiError: FakeApiError };
    return require(id);
  });
  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(React.createElement(ProfessionalReferralsPanel, { profileId: PROFILE_A }));
  });
  try {
    const text = JSON.stringify(view.toJSON());
    assert.doesNotMatch(text, /Loading the matters you can refer/);
    assert.match(text, /Manage agent connections/);
    assert.doesNotMatch(text, /California/);
  } finally {
    await TestRenderer.act(async () => view.unmount());
  }
});
