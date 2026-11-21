import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);

class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

const apiStub = {
  ApiError,
  req: async () => {
    throw new Error("unexpected live req() in unit test");
  },
  reqRaw: async () => {
    throw new Error("unexpected live reqRaw() in unit test");
  },
  api: {
    myProfiles: async () => [],
  },
};

const resolveWithApi = (id) => {
  if (id === "./api" || id === "../lib/api") return apiStub;
  if (id.endsWith(".css")) return {};
  return require(id);
};

const billingApiMod = loadSource("../src/lib/billingApi.ts", resolveWithApi);
const {
  parseMajorToMinor,
  formatMinorCurrency,
  formatMinorForInput,
  computePaymentDelta,
  sanitizeClientQuoteView,
} = billingApiMod;

const resolveComponents = (id) => {
  if (id === "../lib/billingApi") return billingApiMod;
  if (id === "../lib/api" || id === "./api") return apiStub;
  if (id.endsWith(".css")) return {};
  return require(id);
};

const { ClientBillingPanel, QUOTE_ACCEPTANCE_SCOPE_BANNER } = loadSource(
  "../src/components/ClientBillingPanel.tsx",
  resolveComponents,
);
const { BillingConsolePanel } = loadSource(
  "../src/components/BillingConsolePanel.tsx",
  resolveComponents,
);

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (typeof node === "object" && node.children) return textOf(node.children);
  return "";
}

function findButton(root, label) {
  return root.findAllByType("button").find((b) => textOf(b).includes(label));
}

async function render(element) {
  let renderer;
  await act(async () => {
    renderer = TestRenderer.create(element);
  });
  return renderer;
}

const HASH_A = "a".repeat(64);
const HASH_B = "b".repeat(64);

function sampleQuote(overrides = {}) {
  const baseRevision = {
    id: "qrev_1",
    revision: 2,
    quote_hash: HASH_A,
    quoted_work_title: "Tenancy deposit review",
    quoted_work_description: "Fixed-price review of deposit claim and letter before action.",
    inclusions: ["Written legal review", "Draft formal letter"],
    exclusions: ["Court representation"],
    total_minor: 25000,
    currency: "GBP",
    tax_lines: [{ label: "VAT", amount_minor: 5000, rate_bps: 2000 }],
    terms: "Payment due in advance before work starts.",
    terms_version: "v1",
    cancellation_terms: "Full refund if cancelled before work begins.",
    payment_due_days: 14,
    expires_at: "2026-12-01T12:00:00Z",
    work_plan_id: null,
    work_plan_revision: null,
    uses_legal_agents: false,
    drafted_by_agent: false,
    internal_estimate_minor: 98765,
    created_at: "2026-11-20T10:00:00Z",
    ...(overrides.revision ?? {}),
  };

  return {
    id: "q_1",
    matter_id: "m_1",
    client_user_id: "u_client",
    payee_agent_id: "ag_firm",
    payee_display_name: "Okafor Law LLP",
    payee_handle: "okafor-law",
    follows_quote_id: null,
    status: "sent",
    current_revision: baseRevision.revision,
    current_hash: baseRevision.quote_hash,
    open_for_acceptance: true,
    approved_revision: baseRevision.revision,
    approved_at: "2026-11-20T10:05:00Z",
    sent_at: "2026-11-20T10:06:00Z",
    accepted_at: null,
    declined_at: null,
    withdrawn_at: null,
    expired_at: null,
    drafted_by_agent: false,
    payment_step: "manual",
    payment_instructions: "Pay via bank transfer citing your invoice number.",
    notices: {
      agreement_scope: "Agreement between client and named professional only.",
      payment_handling: "You pay the named professional directly.",
      retention: "Retained per legal obligations.",
    },
    created_at: "2026-11-20T10:00:00Z",
    revisions: [baseRevision],
    approvals: [
      {
        id: "app_1",
        revision: baseRevision.revision,
        quote_hash: baseRevision.quote_hash,
        decision: "approved",
        reason: null,
        approver_display_name: "Ada Okafor",
        created_at: "2026-11-20T10:05:00Z",
      },
    ],
    ...overrides,
    revision: baseRevision,
  };
}

function sampleInvoice(overrides = {}) {
  return {
    id: "inv_1",
    invoice_number: "INV-0001",
    sequence_number: 1,
    quote_id: "q_1",
    quote_revision: 2,
    quote_hash: HASH_A,
    acceptance_id: "acc_1",
    supersedes_invoice_id: null,
    matter_id: "m_1",
    payer_user_id: "u_client",
    payer_display_name: "Jordan Taylor",
    payee_agent_id: "ag_firm",
    payee_display_name: "Okafor Law LLP",
    payee_handle: "okafor-law",
    quoted_work_title: "Tenancy deposit review",
    quoted_work_summary: "Fixed-price review of deposit claim.",
    total_minor: 1999,
    currency: "GBP",
    tax_lines: [],
    platform_fee_minor: 0,
    payment_step: "manual",
    payment_instructions: "Bank transfer to Okafor Law LLP citing INV-0001.",
    status: "issued",
    payment_state: "unpaid",
    refunded_total_minor: 0,
    work_hold_state: "held",
    work_released_at: null,
    delivery_state: "not_delivered",
    delivery_receipt_id: null,
    delivered_at: null,
    undelivered_notes: null,
    issued_at: "2026-11-20T11:00:00Z",
    due_at: "2026-12-04T11:00:00Z",
    paid_at: null,
    voided_at: null,
    void_reason: null,
    payment: null,
    refunds: [],
    disputes: [],
    events: [],
    notices: {
      payment_handling: "You pay the named professional directly.",
      agreement_scope: "Agreement between client and named professional only.",
      retention: "Retained per legal obligations.",
    },
    ...overrides,
  };
}

// ============================================================================
// 1. Pure integer-safe currency helper tests
// ============================================================================

test("parseMajorToMinor: handles float-hazard decimals and whole numbers with exact integer math", () => {
  assert.equal(parseMajorToMinor("19.99"), 1999);
  assert.equal(parseMajorToMinor("0.10"), 10);
  assert.equal(parseMajorToMinor("0.1"), 10);
  assert.equal(parseMajorToMinor("0.20"), 20);
  assert.equal(parseMajorToMinor("0.29"), 29);
  assert.equal(parseMajorToMinor("1.15"), 115);
  assert.equal(parseMajorToMinor("1234.56"), 123456);
  assert.equal(parseMajorToMinor("100"), 10000);
  assert.equal(parseMajorToMinor("0"), 0);
  assert.equal(parseMajorToMinor("0.00"), 0);
  assert.equal(parseMajorToMinor("0.01"), 1);
  assert.equal(parseMajorToMinor(".50"), 50);
  assert.equal(parseMajorToMinor("  42.05  "), 4205);
  assert.equal(Number.isSafeInteger(parseMajorToMinor("19.99")), true);
});

test("parseMajorToMinor: rejects negative, 3+ decimal places, non-numeric, and unsafe values", () => {
  assert.equal(parseMajorToMinor("12.345"), null);
  assert.equal(parseMajorToMinor("0.001"), null);
  assert.equal(parseMajorToMinor("-5"), null);
  assert.equal(parseMajorToMinor("-0.01"), null);
  assert.equal(parseMajorToMinor("abc"), null);
  assert.equal(parseMajorToMinor(""), null);
  assert.equal(parseMajorToMinor("   "), null);
  assert.equal(parseMajorToMinor("."), null);
  assert.equal(parseMajorToMinor("12."), null);
  assert.equal(parseMajorToMinor("1.2.3"), null);
  assert.equal(parseMajorToMinor("1e2"), null);
  assert.equal(parseMajorToMinor("£19.99"), null);
  assert.equal(parseMajorToMinor("999999999999999999"), null);
});

test("formatMinorCurrency and formatMinorForInput: exact integer-derived formatting", () => {
  assert.equal(formatMinorCurrency(1999, "GBP"), "£19.99");
  assert.equal(formatMinorCurrency(25000, "EUR"), "€250.00");
  assert.equal(formatMinorCurrency(1500, "USD"), "$15.00");
  assert.equal(formatMinorCurrency(0, "GBP"), "£0.00");
  assert.equal(formatMinorCurrency(5, "USD"), "$0.05");
  assert.equal(formatMinorCurrency(123456, "GBP"), "£1,234.56");
  assert.equal(formatMinorCurrency(-1999, "GBP"), "-£19.99");
  assert.equal(formatMinorCurrency(10000, "CHF"), "CHF 100.00");
  assert.equal(formatMinorCurrency(5000, "sek"), "SEK 50.00");

  assert.equal(formatMinorForInput(1999), "19.99");
  assert.equal(formatMinorForInput(5), "0.05");
  assert.equal(formatMinorForInput(123456), "1234.56");

  assert.throws(() => formatMinorCurrency(19.99, "GBP"), RangeError);
  assert.throws(() => formatMinorForInput(1.5), RangeError);
});

test("computePaymentDelta: detects exact, underpaid, and overpaid in integer minor units", () => {
  assert.deepEqual(computePaymentDelta(1999, 1999), { kind: "exact", diffMinor: 0 });
  assert.deepEqual(computePaymentDelta(1999, 1500), { kind: "underpaid", diffMinor: 499 });
  assert.deepEqual(computePaymentDelta(1999, 2500), { kind: "overpaid", diffMinor: 501 });
  assert.throws(() => computePaymentDelta(19.99, 1999), RangeError);
  assert.throws(() => computePaymentDelta(1999, 19.99), RangeError);
});

test("sanitizeClientQuoteView: strips internal_estimate_minor and firm-private fields completely", () => {
  const dirty = sampleQuote({
    internal_estimate_minor: 55555,
    revision: { internal_estimate_minor: 98765 },
  });
  const sanitized = sanitizeClientQuoteView(dirty);

  assert.equal("internal_estimate_minor" in sanitized, false);
  assert.equal("internal_estimate_minor" in sanitized.revision, false);
  assert.equal("revisions" in sanitized, false);
  assert.equal("approvals" in sanitized, false);
  assert.equal(sanitized.approved_revision, null);
  assert.equal(JSON.stringify(sanitized).includes("internal_estimate_minor"), false);
  assert.equal(JSON.stringify(sanitized).includes("98765"), false);
  assert.equal(JSON.stringify(sanitized).includes("55555"), false);

  // Client-visible fields remain intact
  assert.equal(sanitized.revision.total_minor, 25000);
  assert.equal(sanitized.revision.quote_hash, HASH_A);
  assert.equal(sanitized.revision.quoted_work_title, "Tenancy deposit review");
});

// ============================================================================
// 2. ClientBillingPanel tests
// ============================================================================

test("ClientBillingPanel: strips internal_estimate_minor, shows scope banner, accepts exact quote, and handles invoices/disputes", async () => {
  const calls = { accept: [], decline: [], receipt: [], dispute: [] };
  const quoteWithSecret = sampleQuote({
    revision: { internal_estimate_minor: 77777 },
  });
  const paidInvoice = sampleInvoice({
    id: "inv_paid",
    invoice_number: "INV-0002",
    total_minor: 1500,
    currency: "USD",
    status: "paid",
    payment_state: "paid",
    work_hold_state: "released",
    paid_at: "2026-11-20T12:00:00Z",
    payment: {
      id: "pay_1",
      payment_step: "manual",
      amount_minor: 1500,
      currency: "USD",
      payment_reference: "WIRE-44",
      recorded_by_display_name: "Ada Okafor",
      recorded_at: "2026-11-20T12:00:00Z",
    },
  });
  const heldInvoice = sampleInvoice({ id: "inv_held", invoice_number: "INV-0001" });

  const client = {
    async listQuotes() {
      return { quotes: [quoteWithSecret] };
    },
    async listInvoices() {
      return { invoices: [heldInvoice, paidInvoice] };
    },
    async acceptQuote(quoteId, body) {
      calls.accept.push({ quoteId, body });
      return {
        acceptance: {
          id: "acc_2",
          quote_id: quoteId,
          revision: body.expected_revision,
          quote_hash: body.expected_quote_hash,
          matter_id: "m_1",
          accepted_at: "2026-11-21T01:00:00Z",
        },
        quote: sampleQuote({ status: "accepted", open_for_acceptance: false }),
        invoice: sampleInvoice({
          id: "inv_new",
          invoice_number: "INV-0003",
          total_minor: 25000,
          currency: "GBP",
        }),
      };
    },
    async declineQuote(quoteId, body) {
      calls.decline.push({ quoteId, body });
      return sampleQuote({ status: "declined", open_for_acceptance: false });
    },
    async downloadInvoiceReceipt(invoiceId, format) {
      calls.receipt.push({ invoiceId, format });
      return {
        contentType: "text/html",
        filename: `receipt-${invoiceId}.html`,
        text: "<html>receipt</html>",
        blob: null,
      };
    },
    async openDispute(invoiceId, body) {
      calls.dispute.push({ invoiceId, body });
      return {
        id: "disp_1",
        invoice_id: invoiceId,
        reason: body.reason,
        status: "open",
        created_at: "2026-11-21T02:00:00Z",
      };
    },
  };

  const r = await render(React.createElement(ClientBillingPanel, { matterId: "m_1", client }));
  const rendered = textOf(r.toJSON());

  assert.ok(rendered.includes(QUOTE_ACCEPTANCE_SCOPE_BANNER));
  assert.ok(rendered.includes("Tenancy deposit review"));
  assert.ok(rendered.includes("£250.00"));
  assert.ok(rendered.includes("Written legal review"));
  assert.ok(rendered.includes("Court representation"));
  assert.ok(rendered.includes("VAT"));
  assert.ok(rendered.includes("£50.00"));
  assert.ok(rendered.includes(HASH_A));
  assert.ok(rendered.includes("Work held until payment confirmed"));
  assert.ok(!rendered.includes("777.77"), "internal estimate must NEVER be rendered to client");
  assert.ok(!rendered.includes("77777"), "internal estimate minor units must NEVER be rendered");

  // Accept exact quote
  await act(async () => {
    findButton(r.root, "Accept exact quote").props.onClick();
  });
  assert.equal(calls.accept.length, 1);
  assert.equal(calls.accept[0].quoteId, "q_1");
  assert.equal(calls.accept[0].body.expected_revision, 2);
  assert.equal(calls.accept[0].body.expected_quote_hash, HASH_A);
  assert.match(calls.accept[0].body.operation_id, /.+/);
  assert.ok(textOf(r.toJSON()).includes("INV-0003"));

  // Download receipt on paid invoice
  await act(async () => {
    findButton(r.root, "Download receipt").props.onClick();
  });
  assert.equal(calls.receipt.length, 1);
  assert.equal(calls.receipt[0].invoiceId, "inv_paid");

  // Open dispute on first invoice
  await act(async () => {
    findButton(r.root, "Open dispute").props.onClick();
  });
  const [disputeTextarea] = r.root.findAllByType("textarea");
  await act(async () => {
    disputeTextarea.props.onChange({ target: { value: "Invoice amount does not match discussion." } });
  });
  const [disputeForm] = r.root.findAllByType("form");
  await act(async () => {
    await disputeForm.props.onSubmit({ preventDefault() {} });
  });
  assert.equal(calls.dispute.length, 1);
  assert.equal(calls.dispute[0].body.reason, "Invoice amount does not match discussion.");
  assert.ok(textOf(r.toJSON()).includes("Disputed"));
});

// ============================================================================
// 3. BillingConsolePanel tests
// ============================================================================

test("BillingConsolePanel: settings off by default, integer-only quote creation/approval, live payment delta warning, refund & dispute resolution", async () => {
  const calls = {
    updateSettings: [],
    createQuote: [],
    approveQuote: [],
    confirmPayment: [],
    resolveDispute: [],
  };

  let currentSettings = {
    agent_id: "ag_firm",
    enabled: false,
    payment_step: "manual",
    payment_instructions: "",
    terms_version: "v1",
    default_terms: "Standard terms",
    default_cancellation_terms: "Full refund before work starts",
    default_due_days: 14,
    max_payment_reminders: 3,
    revision: 1,
  };

  const draftQuote = sampleQuote({
    id: "q_draft",
    status: "draft",
    current_revision: 1,
    current_hash: HASH_B,
    open_for_acceptance: false,
    revision: { revision: 1, quote_hash: HASH_B, internal_estimate_minor: 10000 },
  });

  const issuedWithDispute = sampleInvoice({
    id: "inv_open",
    invoice_number: "INV-0010",
    total_minor: 1999,
    currency: "GBP",
    status: "issued",
    disputes: [
      {
        id: "disp_open",
        reason: "Clarifying payment instructions",
        status: "open",
        resolution_note: null,
        resolved_at: null,
        created_at: "2026-11-20T15:00:00Z",
      },
    ],
  });

  const client = {
    async getBillingSettings() {
      return currentSettings;
    },
    async updateBillingSettings(agentId, body) {
      calls.updateSettings.push({ agentId, body });
      currentSettings = { ...currentSettings, ...body, revision: currentSettings.revision + 1 };
      return currentSettings;
    },
    async listQuotes() {
      return { quotes: [draftQuote] };
    },
    async listInvoices() {
      return { invoices: [issuedWithDispute] };
    },
    async createQuote(body) {
      calls.createQuote.push(body);
      return sampleQuote({
        id: "q_created",
        status: "draft",
        current_revision: 1,
        current_hash: HASH_A,
        revision: {
          revision: 1,
          quote_hash: HASH_A,
          quoted_work_title: body.quoted_work_title,
          total_minor: body.total_minor,
          currency: body.currency,
          internal_estimate_minor: body.internal_estimate_minor,
        },
      });
    },
    async approveQuote(quoteId, body) {
      calls.approveQuote.push({ quoteId, body });
      return {
        approval_id: "app_new",
        decision: "approved",
        quote: { ...draftQuote, status: "sent", open_for_acceptance: true },
      };
    },
    async confirmInvoicePayment(invoiceId, body) {
      calls.confirmPayment.push({ invoiceId, body });
      return {
        payment_id: "pay_ok",
        invoice: {
          ...issuedWithDispute,
          status: "paid",
          payment_state: "paid",
          work_hold_state: "released",
          payment: {
            id: "pay_ok",
            payment_step: "manual",
            amount_minor: body.amount_minor,
            currency: body.currency,
            payment_reference: body.payment_reference,
            recorded_by_display_name: "Ada Okafor",
            recorded_at: "2026-11-21T03:00:00Z",
          },
        },
      };
    },
    async resolveDispute(invoiceId, disputeId, body) {
      calls.resolveDispute.push({ invoiceId, disputeId, body });
      return {
        id: disputeId,
        invoice_id: invoiceId,
        status: body.status,
        resolution_note: body.resolution_note,
        resolved_at: "2026-11-21T03:30:00Z",
      };
    },
  };

  const profiles = [
    {
      id: "prof_1",
      agent_id: "ag_firm",
      agent_type: "firm",
      display_name: "Okafor Law LLP",
      jurisdictions: ["England & Wales"],
      practice_areas: ["Housing"],
      languages: ["en"],
      publication_state: "published",
      verified: true,
      handle: "okafor-law",
    },
  ];

  const r = await render(
    React.createElement(BillingConsolePanel, { profiles, client, initialSubTab: "settings" }),
  );

  // 1) Settings tab: billing off by default, save enables with integer due days
  const enabledCheckbox = r.root.find((n) => n.type === "input" && n.props.type === "checkbox");
  assert.equal(enabledCheckbox.props.checked, false);
  await act(async () => {
    enabledCheckbox.props.onChange({ target: { checked: true } });
  });
  await act(async () => {
    await r.root.findByType("form").props.onSubmit({ preventDefault() {} });
  });
  assert.equal(calls.updateSettings.length, 1);
  assert.equal(calls.updateSettings[0].agentId, "ag_firm");
  assert.equal(calls.updateSettings[0].body.enabled, true);
  assert.equal(calls.updateSettings[0].body.payment_step, "manual");
  assert.equal(calls.updateSettings[0].body.default_due_days, 14);
  assert.equal(Number.isSafeInteger(calls.updateSettings[0].body.default_due_days), true);

  // 2) Quotes tab: firm-private internal estimate label visible, exact hash approval
  await act(async () => {
    findButton(r.root, "Quotes").props.onClick();
  });
  assert.ok(
    textOf(r.toJSON()).includes("Firm-private internal estimate — hidden from client"),
  );
  await act(async () => {
    findButton(r.root, "Approve exact quote").props.onClick();
  });
  assert.equal(calls.approveQuote.length, 1);
  assert.equal(calls.approveQuote[0].quoteId, "q_draft");
  assert.equal(calls.approveQuote[0].body.expected_revision, 1);
  assert.equal(calls.approveQuote[0].body.expected_quote_hash, HASH_B);

  // Create quote with float-hazard price "19.99" and internal estimate "0.10"
  await act(async () => {
    findButton(r.root, "New quote").props.onClick();
  });
  const inputs = r.root.findAllByType("input");
  const textareas = r.root.findAllByType("textarea");
  const matterInput = inputs.find((i) => i.props.placeholder === "Matter ID");
  const titleInput = inputs.find((i) => i.props.placeholder?.includes("Tenancy deposit"));
  const totalInput = inputs.find((i) => i.props.placeholder === "250.00");
  const internalEstInput = inputs.find((i) =>
    i.props.placeholder?.includes("Optional internal cost estimate"),
  );
  const descArea = textareas.find((t) =>
    t.props.placeholder?.includes("Describe the fixed-price work"),
  );
  const termsArea = textareas.find((t) => t.props.placeholder === "Fixed-price billing terms");

  await act(async () => {
    matterInput.props.onChange({ target: { value: "m_99" } });
    titleInput.props.onChange({ target: { value: "Contract review" } });
    descArea.props.onChange({ target: { value: "Review residential lease clauses." } });
    totalInput.props.onChange({ target: { value: "19.99" } });
    internalEstInput.props.onChange({ target: { value: "0.10" } });
    termsArea.props.onChange({ target: { value: "Fixed fee due in advance." } });
  });
  await act(async () => {
    await r.root.findByType("form").props.onSubmit({ preventDefault() {} });
  });
  assert.equal(calls.createQuote.length, 1);
  assert.equal(calls.createQuote[0].total_minor, 1999);
  assert.equal(calls.createQuote[0].internal_estimate_minor, 10);
  assert.equal(Number.isSafeInteger(calls.createQuote[0].total_minor), true);

  // 3) Invoices & Payments tab: live underpaid/overpaid/exact delta warnings & strict body keys
  await act(async () => {
    findButton(r.root, "Invoices & payments").props.onClick();
  });
  const invoiceInputs = r.root.findAllByType("input");
  const receivedInput = invoiceInputs.find((i) => i.props.placeholder === "19.99");
  const refInput = invoiceInputs.find((i) => i.props.placeholder?.includes("BACS-2026"));

  // Underpaid warning
  await act(async () => {
    receivedInput.props.onChange({ target: { value: "15.00" } });
  });
  assert.ok(textOf(r.toJSON()).includes("Underpaid by £4.99"));

  // Overpaid warning
  await act(async () => {
    receivedInput.props.onChange({ target: { value: "25.00" } });
  });
  assert.ok(textOf(r.toJSON()).includes("Overpaid by £5.01"));

  // Exact match and submit
  await act(async () => {
    receivedInput.props.onChange({ target: { value: "19.99" } });
    refInput.props.onChange({ target: { value: "BACS-2026-0099" } });
  });
  assert.ok(textOf(r.toJSON()).includes("Exact match"));

  const forms = r.root.findAllByType("form");
  await act(async () => {
    await forms[0].props.onSubmit({ preventDefault() {} });
  });
  assert.equal(calls.confirmPayment.length, 1);
  assert.equal(calls.confirmPayment[0].invoiceId, "inv_open");
  assert.equal(calls.confirmPayment[0].body.amount_minor, 1999);
  assert.equal(calls.confirmPayment[0].body.currency, "GBP");
  assert.equal(calls.confirmPayment[0].body.payment_reference, "BACS-2026-0099");
  assert.deepEqual(
    Object.keys(calls.confirmPayment[0].body).sort(),
    ["amount_minor", "currency", "operation_id", "payment_reference"],
    "ConfirmPaymentBody must not send extra forbidden fields",
  );

  // 4) Resolve open dispute
  const disputeNoteInput = r.root
    .findAllByType("input")
    .find((i) => i.props.placeholder === "Document the resolution");
  await act(async () => {
    disputeNoteInput.props.onChange({ target: { value: "Provided clarified bank reference." } });
  });
  const disputeForms = r.root.findAllByType("form");
  await act(async () => {
    await disputeForms[disputeForms.length - 1].props.onSubmit({ preventDefault() {} });
  });
  assert.equal(calls.resolveDispute.length, 1);
  assert.equal(calls.resolveDispute[0].disputeId, "disp_open");
  assert.equal(calls.resolveDispute[0].body.status, "resolved");
  assert.equal(calls.resolveDispute[0].body.resolution_note, "Provided clarified bank reference.");
});

test("BillingConsolePanel: voids unpaid invoice and records partial refund using integer minor units only", async () => {
  const calls = { voidInv: [], refund: [] };
  const unpaid = sampleInvoice({ id: "inv_u", invoice_number: "INV-0020", status: "issued" });
  const paid = sampleInvoice({
    id: "inv_p",
    invoice_number: "INV-0021",
    total_minor: 25000,
    currency: "EUR",
    status: "paid",
    payment_state: "paid",
    work_hold_state: "released",
    payment: {
      id: "pay_21",
      payment_step: "manual",
      amount_minor: 25000,
      currency: "EUR",
      payment_reference: "SEPA-21",
      recorded_by_display_name: "Ada Okafor",
      recorded_at: "2026-11-20T12:00:00Z",
    },
  });

  const client = {
    async getBillingSettings() {
      return {
        agent_id: "ag_firm",
        enabled: true,
        payment_step: "manual",
        payment_instructions: "",
        terms_version: "v1",
        default_terms: "",
        default_cancellation_terms: "",
        default_due_days: 14,
        max_payment_reminders: 3,
        revision: 1,
      };
    },
    async listQuotes() {
      return { quotes: [] };
    },
    async listInvoices() {
      return { invoices: [unpaid, paid] };
    },
    async voidInvoice(invoiceId, body) {
      calls.voidInv.push({ invoiceId, body });
      return {
        invoice: { ...unpaid, status: "void", payment_state: "void", void_reason: body.reason },
        reissued_invoice: null,
      };
    },
    async createRefund(invoiceId, body) {
      calls.refund.push({ invoiceId, body });
      return {
        refund: {
          id: "ref_1",
          invoice_id: invoiceId,
          amount_minor: body.amount_minor,
          currency: body.currency,
          reason: body.reason,
          reason_code: body.reason_code,
          refund_reference: body.refund_reference,
          recorded_at: "2026-11-21T04:00:00Z",
        },
        invoice: {
          ...paid,
          status: "partly_refunded",
          refunded_total_minor: body.amount_minor,
        },
      };
    },
  };

  const r = await render(
    React.createElement(BillingConsolePanel, { profiles: [], client, initialSubTab: "invoices" }),
  );

  // Void unpaid invoice
  await act(async () => {
    findButton(r.root, "Void unpaid invoice").props.onClick();
  });
  const voidTextarea = r.root
    .findAllByType("textarea")
    .find((t) => t.props.placeholder?.includes("why this unpaid invoice"));
  await act(async () => {
    voidTextarea.props.onChange({ target: { value: "Client requested updated scope" } });
  });
  const voidForms = r.root.findAllByType("form");
  await act(async () => {
    await voidForms[voidForms.length - 1].props.onSubmit({ preventDefault() {} });
  });
  assert.equal(calls.voidInv.length, 1);
  assert.equal(calls.voidInv[0].invoiceId, "inv_u");
  assert.equal(calls.voidInv[0].body.reason, "Client requested updated scope");

  // Switch to paid invoice and record a partial refund of "100.50" -> 10050
  await act(async () => {
    findButton(r.root, "INV-0021").props.onClick();
  });
  await act(async () => {
    findButton(r.root, "Record refund").props.onClick();
  });
  const refundAmtInput = r.root
    .findAllByType("input")
    .find((i) => i.props.placeholder === "250.00");
  const refundRefInput = r.root
    .findAllByType("input")
    .find((i) => i.props.placeholder?.includes("REFUND-2026"));
  const refundReasonArea = r.root
    .findAllByType("textarea")
    .find((t) => t.props.placeholder?.includes("recording this refund"));
  await act(async () => {
    refundAmtInput.props.onChange({ target: { value: "100.50" } });
    refundRefInput.props.onChange({ target: { value: "REFUND-2026-007" } });
    refundReasonArea.props.onChange({ target: { value: "Agreed goodwill reduction" } });
  });
  const refundForms = r.root.findAllByType("form");
  await act(async () => {
    await refundForms[refundForms.length - 1].props.onSubmit({ preventDefault() {} });
  });
  assert.equal(calls.refund.length, 1);
  assert.equal(calls.refund[0].invoiceId, "inv_p");
  assert.equal(calls.refund[0].body.amount_minor, 10050);
  assert.equal(Number.isSafeInteger(calls.refund[0].body.amount_minor), true);
  assert.equal(calls.refund[0].body.currency, "EUR");
  assert.equal(calls.refund[0].body.refund_reference, "REFUND-2026-007");
});

test("billingApi runtime guards reject non-integer money values before network call", () => {
  assert.throws(
    () =>
      billingApiMod.confirmInvoicePayment("inv_1", {
        amount_minor: 19.99,
        currency: "GBP",
        payment_reference: "REF-1",
        operation_id: "op-1",
      }),
    RangeError,
  );
  assert.throws(
    () =>
      billingApiMod.createQuote({
        matter_id: "m_1",
        payee_agent_id: "ag_1",
        quoted_work_title: "Work",
        quoted_work_description: "Desc",
        total_minor: 12.34,
        currency: "GBP",
        terms: "Terms",
        expires_at: "2026-12-01T00:00:00Z",
        operation_id: "op-2",
      }),
    RangeError,
  );
});
