// Dev-only preview mock fetch router for Wave 2 endpoints
// (grounded research, referrals, firm legal agents, and billing).
// Imported only by src/preview/fixtures.ts (preview.html) and never bundled into production.
import { setTokenProvider } from "../lib/api";
import type {
  BillingNotices,
  BillingSettings,
  InvoiceDocumentPayload,
  InvoiceView,
  QuoteView,
} from "../lib/billingApi";
import { formatMinorCurrency } from "../lib/billingApi";
import type {
  GroundedResearchRequest,
  GroundedResearchResponse,
  JurisdictionsCatalogResponse,
} from "../lib/groundedResearchApi";
import type {
  LegalAgentCard,
  LegalWorkOrder,
  LegalWorkProduct,
} from "../lib/legalAgentsApi";
import type {
  BulkCoverageStatus,
  BulkReviewDocumentCoverage,
  BulkReviewSet,
  FilingPackage,
  FilingSubmission,
  FilingSubmissionChannel,
  LegalWorkPlan,
  LegalWorkPlanStep,
  NegotiationAuthority,
  NegotiationPosition,
  WebResearchFinding,
} from "../lib/legalAgentsPhasesApi";
import type { ReferralRecord } from "../lib/referralsApi";

const PREVIEW_NOTICES: BillingNotices = {
  agreement_scope:
    "Preview notice: Accepting a quote agrees to the stated price and scope only. It does not grant disclosure consent or substitute for engagement terms.",
  payment_handling:
    "Preview notice: Manual off-platform payment confirmation. Recourse does not hold client funds.",
  retention:
    "Preview notice: Billing records are retained for audit and dispute tracking.",
};

const PREVIEW_RESEARCH_NOTICE =
  "Preview mode: Non-binding statutory and case-law pointers for illustration only. Not verified official corpus and not legal advice.";

const HASH_A = "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90";
const HASH_B = "b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90a1";
const HASH_C = "c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2";
const HASH_D = "d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3";

function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function createInitialState() {
  const catalog: JurisdictionsCatalogResponse = {
    jurisdictions: ["EU", "US-FED", "US-CA", "US-NY", "UK"],
    public_api_jurisdictions: ["EU", "US-FED", "US-CA", "US-NY", "UK"],
    grounded_jurisdictions: ["EU", "US-FED", "US-CA", "US-NY", "UK"],
    eu_us_legal_adapters_enabled: true,
    web_grounding_enabled: true,
    provenance_classes: [
      {
        code: "open_alvary_official",
        description: "Verified official corpus (requires explicit jurisdiction verification).",
        verified_official_corpus: "true",
      },
      {
        code: "public_api",
        description: "Public statutory & case-law API pointer (non-binding).",
        verified_official_corpus: "false",
      },
      {
        code: "web_grounded",
        description: "Web search grounding pointer (non-binding).",
        verified_official_corpus: "false",
      },
    ],
    adapters: [
      {
        jurisdiction_code: "UK",
        country: "GB",
        display_name: "United Kingdom (legislation.gov.uk)",
        languages: ["en"],
        provenance: "public_api",
        source_api: "legislation.gov.uk",
        verification_authority: "The National Archives (preview mock)",
        deadline_rules: ["uk_tenancy_deposit_30d"],
        enabled: true,
        configured: true,
      },
      {
        jurisdiction_code: "EU",
        country: "EU",
        display_name: "European Union (EUR-Lex)",
        languages: ["en"],
        provenance: "public_api",
        source_api: "eur-lex.europa.eu",
        verification_authority: "Publications Office of the EU (preview mock)",
        deadline_rules: ["eu_gdpr_erasure_30d"],
        enabled: true,
        configured: true,
      },
      {
        jurisdiction_code: "US-FED",
        country: "US",
        display_name: "US Federal (eCFR & CourtListener)",
        languages: ["en"],
        provenance: "public_api",
        source_api: "ecfr.gov",
        verification_authority: "OFR / CourtListener (preview mock)",
        deadline_rules: [],
        enabled: true,
        configured: true,
      },
      {
        jurisdiction_code: "US-CA",
        country: "US",
        display_name: "California (Civil Code & CourtListener)",
        languages: ["en"],
        provenance: "public_api",
        source_api: "courtlistener.com",
        verification_authority: "CA Legislature / CourtListener (preview mock)",
        deadline_rules: ["us_ca_security_deposit_21d"],
        enabled: true,
        configured: true,
      },
      {
        jurisdiction_code: "US-NY",
        country: "US",
        display_name: "New York (NY Open Legislation)",
        languages: ["en"],
        provenance: "public_api",
        source_api: "legislation.nysenate.gov",
        verification_authority: "NY Senate (preview mock)",
        deadline_rules: ["us_ny_security_deposit_14d"],
        enabled: true,
        configured: true,
      },
    ],
    non_binding_notice: PREVIEW_RESEARCH_NOTICE,
  };

  const referrals: ReferralRecord[] = [
    {
      id: "ref-preview-client-1",
      referring_profile_id: "p1",
      referring_display_name: "Hale & Okafor Housing Desk (Preview)",
      receiving_profile_id: "p4",
      receiving_display_name: "Carver Employment Chambers (Preview)",
      connection_id: "cn2",
      matter_id: "m-1",
      state: "awaiting_client_approval",
      revision: 1,
      package_hash: HASH_A,
      approved_payload: {
        confirmed_fact_keys: ["jurisdiction", "tenancy_type", "deposit_amount"],
        confirmed_facts: [
          { key: "jurisdiction", value: "England & Wales" },
          { key: "tenancy_type", value: "Assured shorthold tenancy" },
          { key: "deposit_amount", value: "£1,450" },
        ],
        summary:
          "Preview referral: Tenant deposit protection claim with linked statutory penalty question.",
        reason: "Specialist litigation counsel requested for county court deposit penalty claim.",
      },
      client_approved_at: null,
      sent_at: null,
      decided_at: null,
      decision_reason_code: null,
      withdrawn_at: null,
      expires_at: "2026-12-20T10:00:00Z",
      created_at: "2026-11-18T11:30:00Z",
      updated_at: "2026-11-18T11:30:00Z",
      viewer_role: "client",
      replayed: false,
      is_engagement: false,
    },
    {
      id: "ref-preview-in-1",
      referring_profile_id: "p2",
      referring_display_name: "Northgate Tenant Law (Preview)",
      receiving_profile_id: "p1",
      receiving_display_name: "Hale & Okafor Housing Desk (Preview)",
      connection_id: "cn1",
      matter_id: "m-preview-incoming-00000000000001",
      state: "sent",
      revision: 2,
      package_hash: HASH_B,
      approved_payload: {
        confirmed_fact_keys: ["jurisdiction", "deposit_amount"],
        confirmed_facts: [
          { key: "jurisdiction", value: "England & Wales" },
          { key: "deposit_amount", value: "£2,100" },
        ],
        summary:
          "Preview incoming referral: Client-approved residential deposit dispute requiring England & Wales housing review.",
        reason: "Referring firm has a scheduling conflict for the upcoming tribunal window.",
      },
      client_approved_at: "2026-11-19T09:15:00Z",
      sent_at: "2026-11-19T09:15:00Z",
      decided_at: null,
      decision_reason_code: null,
      withdrawn_at: null,
      expires_at: "2026-12-19T09:15:00Z",
      created_at: "2026-11-19T08:40:00Z",
      updated_at: "2026-11-19T09:15:00Z",
      viewer_role: "receiving_lawyer",
      replayed: false,
      is_engagement: false,
    },
  ];

  const legalAgents: LegalAgentCard[] = [
    {
      id: "la-research-1",
      agent_id: "ag-la-research-1",
      agent_type: "legal_agent",
      owner_principal_id: "f1",
      profile_id: "p1",
      professional_agent_id: "r1",
      task_type: "legal_research",
      display_name: "Housing Legal Research Specialist (Preview)",
      client_attribution: "Hale & Okafor LLP",
      supplier: "platform",
      capability_version_id: "cap-lr-v2",
      capability_version: "2.1.0",
      capability_hash: HASH_C,
      capability_state: "enabled",
      task_type_state: "enabled",
      enabled_scopes: [
        {
          jurisdiction: "England & Wales",
          source_scope: "official",
          capability_version_id: "cap-lr-v2",
          enabled_by: "platform-eval",
          enabled_at: "2026-11-01T12:00:00Z",
          evidence_refs: ["eval-2026-11-ew-housing"],
        },
      ],
      inbox_key: "firm:f1:la-research-1",
      client_facing_channel: false,
      public_discoverable: false,
      is_credential: false,
      is_authority_grant: false,
      card_version: 3,
      status: "active",
      paused_at: null,
      suspended_at: null,
    },
    {
      id: "la-docrev-1",
      agent_id: "ag-la-docrev-1",
      agent_type: "legal_agent",
      owner_principal_id: "f1",
      profile_id: "p1",
      professional_agent_id: "r1",
      task_type: "document_review",
      display_name: "Tenancy Agreement Reviewer (Preview)",
      client_attribution: "Hale & Okafor LLP",
      supplier: "platform",
      capability_version_id: "cap-dr-v1",
      capability_version: "1.4.0",
      capability_hash: HASH_D,
      capability_state: "enabled",
      task_type_state: "enabled",
      enabled_scopes: [
        {
          jurisdiction: "England & Wales",
          source_scope: "matter_documents",
          capability_version_id: "cap-dr-v1",
          enabled_by: "platform-eval",
          enabled_at: "2026-11-04T09:00:00Z",
          evidence_refs: ["eval-2026-11-docrev"],
        },
      ],
      inbox_key: "firm:f1:la-docrev-1",
      client_facing_channel: false,
      public_discoverable: false,
      is_credential: false,
      is_authority_grant: false,
      card_version: 2,
      status: "active",
      paused_at: null,
      suspended_at: null,
    },
    {
      id: "la-drafting-1",
      agent_id: "ag-la-drafting-1",
      agent_type: "legal_agent",
      owner_principal_id: "f1",
      profile_id: "p1",
      professional_agent_id: "r1",
      task_type: "drafting",
      display_name: "Pre-Action Letter Drafter (Preview)",
      client_attribution: "Hale & Okafor LLP",
      supplier: "platform",
      capability_version_id: "cap-draft-v0",
      capability_version: "0.9.0",
      capability_hash: HASH_A,
      capability_state: "draft",
      task_type_state: "draft",
      enabled_scopes: [],
      inbox_key: "firm:f1:la-drafting-1",
      client_facing_channel: false,
      public_discoverable: false,
      is_credential: false,
      is_authority_grant: false,
      card_version: 1,
      status: "active",
      paused_at: null,
      suspended_at: null,
    },
  ];

  const workOrders: LegalWorkOrder[] = [
    {
      id: "wo-preview-1",
      revision: 2,
      owner_principal_id: "f1",
      instructing_agent_id: "r1",
      instructing_user_id: "usr_9f2c71",
      legal_agent_instance_id: "la-research-1",
      legal_agent_id: "ag-la-research-1",
      task_type: "legal_research",
      task_type_version_id: "ttv-lr-1",
      capability_version_id: "cap-lr-v2",
      idempotency_key: "wo-idem-preview-1",
      matter_id: "m-1",
      instruction:
        "Preview work order: Research statutory penalties under Housing Act 2004 s.213–214 for late deposit protection.",
      represented_party: "Tenant (Preview Client)",
      jurisdiction: "England & Wales",
      source_scope: "official",
      relevant_dates: { tenancy_end_date: "2026-08-31" },
      desired_output: "legal_memo",
      input_scope_refs: { fact_keys: ["jurisdiction", "tenancy_type", "deposit_amount"] },
      resolved_manifest: { facts: 3, documents: 1 },
      policy_config_id: "cfg1",
      policy_version: 3,
      policy_hash: HASH_A,
      screening_id: "scr1",
      screening_revision: 3,
      substantive_consent_id: "sc-1",
      substantive_consent_revision: 1,
      authority_snapshot: { scope: "legal_advice" },
      authority_hash: HASH_B,
      durable_task_id: "dt-preview-1",
      parent_task_id: null,
      max_delegation_depth: 1,
      max_clarification_rounds: 3,
      clarification_rounds_used: 0,
      clarifications: [],
      budget_max_tokens: 40_000,
      budget_max_cost_usd_nanos: 1_500_000_000,
      budget_reserved_tokens: 0,
      budget_reserved_cost_usd_nanos: 0,
      budget_used_tokens: 12_450,
      budget_used_cost_usd_nanos: 340_000_000,
      deadline_at: "2026-11-25T17:00:00Z",
      expires_at: "2026-12-01T17:00:00Z",
      state: "delivered",
      state_reason: null,
      paused_at: null,
      cancelled_at: null,
      completed_at: "2026-11-19T14:22:00Z",
      late_results: [],
      work_product_id: "wp-preview-1",
      latest_work_product_id: "wp-preview-1",
      work_product_ids: ["wp-preview-1"],
    },
    {
      id: "wo-preview-2",
      revision: 1,
      owner_principal_id: "f1",
      instructing_agent_id: "r1",
      instructing_user_id: "usr_9f2c71",
      legal_agent_instance_id: "la-docrev-1",
      legal_agent_id: "ag-la-docrev-1",
      task_type: "document_review",
      task_type_version_id: "ttv-dr-1",
      capability_version_id: "cap-dr-v1",
      idempotency_key: "wo-idem-preview-2",
      matter_id: "m-1",
      instruction:
        "Preview work order: Review clause 4 deposit terms in Tenancy agreement.pdf and flag unenforceable deduction language.",
      represented_party: "Tenant (Preview Client)",
      jurisdiction: "England & Wales",
      source_scope: "matter_documents",
      relevant_dates: {},
      desired_output: "redline_summary",
      input_scope_refs: { document_ids: ["d1"] },
      resolved_manifest: { documents: 1 },
      policy_config_id: "cfg1",
      policy_version: 3,
      policy_hash: HASH_A,
      screening_id: "scr1",
      screening_revision: 3,
      substantive_consent_id: "sc-1",
      substantive_consent_revision: 1,
      authority_snapshot: { scope: "legal_advice" },
      authority_hash: HASH_C,
      durable_task_id: "dt-preview-2",
      parent_task_id: null,
      max_delegation_depth: 1,
      max_clarification_rounds: 3,
      clarification_rounds_used: 1,
      clarifications: [
        {
          id: "cl-1",
          round: 1,
          direction: "question",
          text: "Should the review also check whether any renewal addendum altered the initial 30-day prescribed information deadline?",
          recorded_at: "2026-11-20T10:15:00Z",
        },
      ],
      budget_max_tokens: 30_000,
      budget_max_cost_usd_nanos: 1_000_000_000,
      budget_reserved_tokens: 15_000,
      budget_reserved_cost_usd_nanos: 400_000_000,
      budget_used_tokens: 4_800,
      budget_used_cost_usd_nanos: 120_000_000,
      deadline_at: "2026-11-26T17:00:00Z",
      expires_at: "2026-12-02T17:00:00Z",
      state: "waiting_clarification",
      state_reason: null,
      paused_at: null,
      cancelled_at: null,
      completed_at: null,
      late_results: [],
    },
  ];

  const workProducts: Record<string, LegalWorkProduct> = {
    "wp-preview-1": {
      id: "wp-preview-1",
      revision: 1,
      work_order_id: "wo-preview-1",
      work_order_revision: 2,
      product_version: 1,
      owner_principal_id: "f1",
      matter_id: "m-1",
      legal_agent_instance_id: "la-research-1",
      task_type: "legal_research",
      capability_version_id: "cap-lr-v2",
      status: "complete",
      is_private: true,
      ai_prepared: true,
      human_reviewed: false,
      archived_inert: false,
      body: {
        summary:
          "Preview work product (firm-private): Under Housing Act 2004 ss.213–214, failure to protect an assured shorthold tenancy deposit within 30 days exposes the landlord to an order to repay the deposit plus a statutory penalty between 1x and 3x the deposit amount.",
        sections: [
          {
            title: "Statutory framework",
            content:
              "Housing Act 2004 s.213 requires protection in an authorised tenancy deposit scheme and service of prescribed information within 30 days of receipt.",
          },
          {
            title: "Suggested lawyer verification steps",
            content:
              "Confirm payment receipt date, verify scheme lookup records (DPS, MyDeposits, TDS), and check whether any written prescribed information was served before issuing a pre-action letter.",
          },
        ],
        redlines: [
          {
            kind: "del",
            text: "The landlord may retain the deposit pending inspection.",
            comment: "Flagged for lawyer review against statutory 30-day rule.",
          },
          {
            kind: "ins",
            text: "The landlord must protect the deposit in an approved scheme within 30 days and return any undisputed balance promptly at tenancy end.",
            comment: "Proposed clause wording for lawyer review.",
          },
        ],
      },
      evidence: [
        {
          citation: "Housing Act 2004, s.213 & s.214",
          quote:
            "Any tenancy deposit paid to a person in connection with a shorthold tenancy must be dealt with in accordance with an authorised scheme within 30 days.",
          anchor_id: "cl-4.5",
        },
      ],
      validation_results: { citation_check: "passed", freshness_check: "fresh" },
      limits: [
        "Preview fixture: Supervising lawyer must verify current statutory amendments before advising the client.",
      ],
      unresolved_issues: [
        "Deposit receipt date from bank statement has not yet been uploaded.",
      ],
      usage: { input_tokens: 9_120, output_tokens: 3_330 },
      resolved_input_manifest: { fact_keys: ["jurisdiction", "tenancy_type", "deposit_amount"] },
      manifest_hash: HASH_C,
      content_hash: HASH_D,
      invalidated_at: null,
      invalidation_reason: null,
      has_docx_export: true,
    },
  };

  const billingSettingsByAgent: Record<string, BillingSettings> = {
    r1: {
      agent_id: "r1",
      enabled: true,
      payment_step: "manual",
      payment_instructions:
        "Preview bank transfer instructions: Sort code 00-00-00 · Account 00000000 (Preview Only — do not send real funds). Quote the invoice number as reference.",
      terms_version: "v1.2",
      default_terms:
        "Preview fixed-fee terms: Scope is limited to the written items listed in the quote. Quoted work begins once payment receipt is confirmed.",
      default_cancellation_terms:
        "Preview cancellation terms: You may cancel before work starts for a full refund.",
      default_due_days: 14,
      max_payment_reminders: 3,
      revision: 2,
    },
  };

  const quotes: QuoteView[] = [
    {
      id: "q-preview-1",
      matter_id: "m-1",
      client_user_id: "usr_client_preview",
      payee_agent_id: "r1",
      payee_display_name: "Hale & Okafor Housing Desk",
      payee_handle: "hale-okafor-housing",
      follows_quote_id: null,
      status: "sent",
      current_revision: 1,
      current_hash: HASH_A,
      open_for_acceptance: true,
      approved_revision: 1,
      approved_at: "2026-11-18T14:00:00Z",
      sent_at: "2026-11-18T14:05:00Z",
      accepted_at: null,
      declined_at: null,
      withdrawn_at: null,
      expired_at: null,
      drafted_by_agent: false,
      payment_step: "manual",
      payment_instructions: billingSettingsByAgent.r1.payment_instructions,
      notices: PREVIEW_NOTICES,
      revision: {
        id: "qr-preview-1",
        revision: 1,
        quote_hash: HASH_A,
        quoted_work_title: "Pre-Action Deposit Claim Letter & Evidence Review (Preview)",
        quoted_work_description:
          "Fixed-fee review of tenancy agreement, deposit protection scheme search records, and a formal Letter Before Claim under the Pre-Action Protocol.",
        inclusions: [
          "Review of tenancy agreement and correspondence",
          "Drafting and lawyer sign-off on Letter Before Claim",
          "One 20-minute review call to confirm next steps",
        ],
        exclusions: [
          "County court issue fees or representation at a hearing",
          "Claims outside England & Wales",
        ],
        total_minor: 35000,
        currency: "GBP",
        tax_lines: [{ label: "VAT", amount_minor: 5833, rate_bps: 2000 }],
        terms: billingSettingsByAgent.r1.default_terms,
        terms_version: "v1.2",
        cancellation_terms: billingSettingsByAgent.r1.default_cancellation_terms,
        payment_due_days: 14,
        expires_at: "2026-12-18T17:00:00Z",
        work_plan_id: null,
        work_plan_revision: null,
        uses_legal_agents: true,
        legal_agent_disclosure:
          "Hale & Okafor LLP may use firm-private AI legal agents to assist with preliminary research and clause checks. A qualified lawyer reviews all work before delivery.",
        drafted_by_agent: false,
        internal_estimate_minor: 27500,
        created_at: "2026-11-18T13:50:00Z",
      },
      created_at: "2026-11-18T13:50:00Z",
    },
    {
      id: "q-preview-2",
      matter_id: "m-1",
      client_user_id: "usr_client_preview",
      payee_agent_id: "r1",
      payee_display_name: "Hale & Okafor Housing Desk",
      payee_handle: "hale-okafor-housing",
      follows_quote_id: null,
      status: "accepted",
      current_revision: 1,
      current_hash: HASH_B,
      open_for_acceptance: false,
      approved_revision: 1,
      approved_at: "2026-11-12T11:00:00Z",
      sent_at: "2026-11-12T11:05:00Z",
      accepted_at: "2026-11-13T09:20:00Z",
      declined_at: null,
      withdrawn_at: null,
      expired_at: null,
      drafted_by_agent: false,
      payment_step: "manual",
      payment_instructions: billingSettingsByAgent.r1.payment_instructions,
      notices: PREVIEW_NOTICES,
      revision: {
        id: "qr-preview-2",
        revision: 1,
        quote_hash: HASH_B,
        quoted_work_title: "Initial Tenancy Document Assessment (Preview)",
        quoted_work_description:
          "Fixed-fee initial assessment of tenancy deposit clauses and statutory timelines.",
        inclusions: ["Written issue summary", "Statutory timeline checklist"],
        exclusions: ["Correspondence with third parties"],
        total_minor: 15000,
        currency: "GBP",
        tax_lines: [{ label: "VAT", amount_minor: 2500, rate_bps: 2000 }],
        terms: billingSettingsByAgent.r1.default_terms,
        terms_version: "v1.2",
        cancellation_terms: billingSettingsByAgent.r1.default_cancellation_terms,
        payment_due_days: 14,
        expires_at: "2026-11-26T17:00:00Z",
        work_plan_id: null,
        work_plan_revision: null,
        uses_legal_agents: false,
        drafted_by_agent: false,
        internal_estimate_minor: 11000,
        created_at: "2026-11-12T10:45:00Z",
      },
      created_at: "2026-11-12T10:45:00Z",
    },
  ];

  const invoices: InvoiceView[] = [
    {
      id: "inv-preview-1",
      invoice_number: "INV-PREVIEW-0001",
      sequence_number: 1,
      quote_id: "q-preview-2",
      quote_revision: 1,
      quote_hash: HASH_B,
      acceptance_id: "acc-preview-1",
      supersedes_invoice_id: null,
      matter_id: "m-1",
      payer_user_id: "usr_client_preview",
      payer_display_name: "Preview Client",
      payee_agent_id: "r1",
      payee_display_name: "Hale & Okafor Housing Desk",
      payee_handle: "hale-okafor-housing",
      quoted_work_title: "Initial Tenancy Document Assessment (Preview)",
      quoted_work_summary:
        "Fixed-fee initial assessment of tenancy deposit clauses and statutory timelines.",
      total_minor: 15000,
      currency: "GBP",
      tax_lines: [{ label: "VAT", amount_minor: 2500, rate_bps: 2000 }],
      platform_fee_minor: 0,
      payment_step: "manual",
      payment_instructions: billingSettingsByAgent.r1.payment_instructions,
      status: "issued",
      payment_state: "unpaid",
      refunded_total_minor: 0,
      work_hold_state: "held",
      work_released_at: null,
      delivery_state: "not_delivered",
      delivery_receipt_id: null,
      delivered_at: null,
      undelivered_notes: null,
      issued_at: "2026-11-13T09:20:00Z",
      due_at: "2026-11-27T09:20:00Z",
      paid_at: null,
      voided_at: null,
      void_reason: null,
      payment: null,
      refunds: [],
      disputes: [],
      events: [
        {
          id: "ev-1",
          event_kind: "invoice_issued",
          from_status: null,
          to_status: "issued",
          actor_role: "system",
          reason: null,
          metadata: {},
          created_at: "2026-11-13T09:20:00Z",
        },
      ],
      notices: PREVIEW_NOTICES,
    },
    {
      id: "inv-preview-2",
      invoice_number: "INV-PREVIEW-0002",
      sequence_number: 2,
      quote_id: "q-preview-2",
      quote_revision: 1,
      quote_hash: HASH_B,
      acceptance_id: "acc-preview-2",
      supersedes_invoice_id: null,
      matter_id: "m-1",
      payer_user_id: "usr_client_preview",
      payer_display_name: "Preview Client",
      payee_agent_id: "r1",
      payee_display_name: "Hale & Okafor Housing Desk",
      payee_handle: "hale-okafor-housing",
      quoted_work_title: "Tenancy Deposit Evidence Bundle Check (Preview)",
      quoted_work_summary: "Fixed-fee check of deposit evidence bundle.",
      total_minor: 24000,
      currency: "GBP",
      tax_lines: [{ label: "VAT", amount_minor: 4000, rate_bps: 2000 }],
      platform_fee_minor: 0,
      payment_step: "manual",
      payment_instructions: billingSettingsByAgent.r1.payment_instructions,
      status: "paid",
      payment_state: "paid",
      refunded_total_minor: 0,
      work_hold_state: "released",
      work_released_at: "2026-11-15T12:10:00Z",
      delivery_state: "delivered",
      delivery_receipt_id: "dr-preview-1",
      delivered_at: "2026-11-16T16:00:00Z",
      undelivered_notes: null,
      issued_at: "2026-11-14T10:00:00Z",
      due_at: "2026-11-28T10:00:00Z",
      paid_at: "2026-11-15T12:10:00Z",
      voided_at: null,
      void_reason: null,
      payment: {
        id: "pay-preview-1",
        payment_step: "manual",
        amount_minor: 24000,
        currency: "GBP",
        payment_reference: "PREVIEW-BACS-9042",
        recorded_by_display_name: "Hale & Okafor Billing Desk",
        recorded_at: "2026-11-15T12:10:00Z",
      },
      refunds: [],
      disputes: [],
      events: [
        {
          id: "ev-2",
          event_kind: "payment_confirmed",
          from_status: "issued",
          to_status: "paid",
          actor_role: "payee",
          reason: null,
          metadata: { payment_reference: "PREVIEW-BACS-9042" },
          created_at: "2026-11-15T12:10:00Z",
        },
      ],
      notices: PREVIEW_NOTICES,
    },
  ];

  const workPlans: LegalWorkPlan[] = [
    {
      id: "wpn-preview-1",
      revision: 2,
      owner_principal_id: "f1",
      profile_id: "p1",
      professional_agent_id: "r1",
      matter_id: "m-1",
      title: "Deposit Penalty Claim — Multi-Step Review & Pre-Action Plan (Preview)",
      jurisdiction: "England & Wales",
      represented_party: "Tenant (Preview Client)",
      status: "active",
      cost_label: "firm_internal_cost",
      currency: "GBP",
      estimated_cost_minor: 365,
      estimated_duration_seconds: 690,
      is_client_price: false,
      grants_authority: false,
      readable_by_legal_agents: false,
      requires_payment_before_start: true,
      quote_id: "q-preview-2",
      invoice_id: "inv-preview-2",
      quoted_step_count: 3,
      paused_at: null,
      cancelled_at: null,
      state_reason: null,
      steps: [
        {
          id: "wps-preview-1",
          work_plan_id: "wpn-preview-1",
          step_order: 1,
          task_type: "bulk_review",
          instruction: "Review tenancy agreement, renewal addendum, and agency email bundle.",
          desired_output: "coverage_ledger_report",
          source_scope: "matter_documents",
          relevant_dates: { tenancy_end_date: "2026-08-31" },
          input_scope_refs: { bulk_review_set_id: "br-preview-1" },
          depends_on_step_ids: [],
          cost_label: "firm_internal_cost",
          estimated_cost_minor: 165,
          estimated_duration_seconds: 390,
          requires_payment_before_start: true,
          quote_id: "q-preview-2",
          invoice_id: "inv-preview-2",
          work_order_id: "wo-preview-1",
          work_product_id: "wp-preview-1",
          status: "completed",
          blocked_reason: null,
        },
        {
          id: "wps-preview-2",
          work_plan_id: "wpn-preview-1",
          step_order: 2,
          task_type: "negotiation_support",
          instruction: "Draft bounded pre-action settlement counter-proposal for lawyer approval.",
          desired_output: "negotiation_position_draft",
          source_scope: "official",
          relevant_dates: {},
          input_scope_refs: {
            negotiation_authority_id: "neg-auth-preview-1",
            negotiation_position_id: "neg-pos-preview-1",
          },
          depends_on_step_ids: ["wps-preview-1"],
          cost_label: "firm_internal_cost",
          estimated_cost_minor: 110,
          estimated_duration_seconds: 120,
          requires_payment_before_start: true,
          quote_id: "q-preview-2",
          invoice_id: "inv-preview-2",
          work_order_id: null,
          work_product_id: null,
          status: "pending",
          blocked_reason: null,
        },
        {
          id: "wps-preview-3",
          work_plan_id: "wpn-preview-1",
          step_order: 3,
          task_type: "filing_preparation",
          instruction: "Prepare Part 8 Claim Form N208 bundle and checklist for lawyer verification.",
          desired_output: "filing_package_bundle",
          source_scope: "official",
          relevant_dates: {},
          input_scope_refs: { filing_package_id: "fp-preview-1" },
          depends_on_step_ids: ["wps-preview-2"],
          cost_label: "firm_internal_cost",
          estimated_cost_minor: 90,
          estimated_duration_seconds: 180,
          requires_payment_before_start: true,
          quote_id: "q-preview-2",
          invoice_id: "inv-preview-2",
          work_order_id: null,
          work_product_id: null,
          status: "blocked_dependency",
          blocked_reason: "dependency_step_2_pending",
        },
      ],
    },
  ];

  const bulkReviews: BulkReviewSet[] = [
    {
      id: "br-preview-1",
      revision: 2,
      owner_principal_id: "f1",
      profile_id: "p1",
      matter_id: "m-1",
      work_order_id: "wo-preview-1",
      title: "Tenancy Agreement & Letting Correspondence Bundle (Preview)",
      set_version: 1,
      set_hash: HASH_A,
      screening_id: "scr1",
      substantive_consent_id: "sc-1",
      total_documents: 3,
      total_stages: 2,
      approved_stages: 1,
      current_stage: 1,
      stage_budget_minor: 250,
      estimated_cost_minor: 165,
      estimated_duration_seconds: 390,
      cost_label: "firm_internal_cost",
      is_sampled: false,
      sampling_label: null,
      conclusion_allowed: false,
      set_conclusion: null,
      status: "in_progress",
      max_delegation_depth: 0,
      coverage_counts: { read: 1, partial: 1, failed: 0, unread: 1 },
      documents: [
        {
          id: "brc-preview-1",
          bulk_review_set_id: "br-preview-1",
          document_id: "doc-tenancy-agreement",
          document_version_id: "dv-1",
          document_sha256: HASH_B,
          stage_number: 1,
          coverage_status: "read",
          is_sampled: false,
          findings_summary: { clause_4: "Deposit protection clause silent on scheme name." },
          failure_reason: null,
        },
        {
          id: "brc-preview-2",
          bulk_review_set_id: "br-preview-1",
          document_id: "doc-checkout-inventory",
          document_version_id: "dv-2",
          document_sha256: HASH_C,
          stage_number: 1,
          coverage_status: "partial",
          is_sampled: false,
          findings_summary: {},
          failure_reason: "Scanned appendix pages 6-8 unreadable; awaiting rescan.",
        },
        {
          id: "brc-preview-3",
          bulk_review_set_id: "br-preview-1",
          document_id: "doc-agency-emails",
          document_version_id: "dv-3",
          document_sha256: HASH_D,
          stage_number: 2,
          coverage_status: "unread",
          is_sampled: false,
          findings_summary: {},
          failure_reason: null,
        },
      ],
    },
  ];

  const webFindings: WebResearchFinding[] = [
    {
      id: "wf-preview-1",
      revision: 1,
      owner_principal_id: "f1",
      matter_id: "m-1",
      work_order_id: "wo-preview-1",
      minimized_query: "Housing Act 2004 section 213 tenancy deposit protection 30 day deadline",
      redactions: ["currency_amount", "party_name"],
      jurisdiction: "UK",
      title: "GOV.UK — Tenancy deposit protection overview (Preview Open-Web Finding)",
      snippet:
        "Landlords must protect assured shorthold tenancy deposits in a government-approved scheme within 30 days of receiving the deposit and provide prescribed information.",
      url: "https://www.gov.uk/tenancy-deposit-protection",
      url_source: "search_adapter",
      source_api: "google_search_grounding",
      retrieved_at: "2026-11-20T09:40:00Z",
      content_sha256: HASH_A,
      rights_note: "public_web_unverified_rights",
      provenance_class: "untrusted_web_finding",
      is_official_authority: false,
      corpus_identifier: null,
      requires_exact_human_review: true,
      verified_by_professional_id: null,
      verified_at: null,
      verification_notes: null,
    },
  ];

  const negotiationAuthorities: NegotiationAuthority[] = [
    {
      id: "neg-auth-preview-1",
      revision: 2,
      owner_principal_id: "f1",
      profile_id: "p1",
      professional_agent_id: "r1",
      matter_id: "m-1",
      client_user_id: "usr_client_preview",
      engagement_reference: "ENG-2026-HOUSING-01",
      counterparty_name: "Marlowe Lettings Ltd",
      approved_channel: "firm_email_gateway",
      objectives: [
        "Full return of £1,450 unprotected deposit",
        "Statutory penalty settlement between 1x and 2x deposit",
      ],
      limits: { minimum_settlement_minor: 220000, currency: "GBP" },
      allowed_concessions: ["14-day instalment window for statutory penalty portion"],
      excluded_terms: ["Confidentiality clause preventing reporting to local council"],
      expires_at: "2026-12-31T17:00:00Z",
      authority_hash: HASH_B,
      client_approved_hash: HASH_B,
      client_approved_at: "2026-11-19T16:10:00Z",
      status: "active",
      revoked_at: null,
    },
  ];

  const negotiationPositions: NegotiationPosition[] = [
    {
      id: "neg-pos-preview-1",
      revision: 2,
      negotiation_authority_id: "neg-auth-preview-1",
      owner_principal_id: "f1",
      matter_id: "m-1",
      work_order_id: "wo-preview-1",
      position_kind: "settlement_offer",
      summary: "Pre-action settlement offer: £1,450 deposit return + £1,450 statutory penalty",
      terms_body: {
        deposit_return_minor: 145000,
        penalty_minor: 145000,
        currency: "GBP",
        payment_window_days: 14,
      },
      terms_hash: HASH_C,
      action_mode: "human_required",
      is_binding_or_settlement: true,
      client_exact_approval_hash: null,
      client_approved_by_user_id: null,
      client_approved_at: null,
      professional_exact_approval_id: "usr_lawyer_preview",
      professional_approved_hash: HASH_C,
      professional_approved_at: "2026-11-20T11:20:00Z",
      channel: "firm_email_gateway",
      channel_approved: true,
      external_contact_blocked: true,
      drafted_by_agent_type: "legal",
      dispatched_by_actor_type: null,
      dispatched_by_user_id: null,
      dispatched_at: null,
      outbox_receipt_reference: null,
      client_visible_receipt: true,
      status: "awaiting_approvals",
    },
  ];

  const filingPackages: FilingPackage[] = [
    {
      id: "fp-preview-1",
      revision: 1,
      owner_principal_id: "f1",
      profile_id: "p1",
      professional_agent_id: "r1",
      matter_id: "m-1",
      client_user_id: "usr_client_preview",
      work_order_id: "wo-preview-1",
      engagement_reference: "ENG-2026-HOUSING-01",
      forum: "County Court Money Claims Centre (England & Wales)",
      jurisdiction: "England & Wales",
      title: "Part 8 Claim Form (Form N208) — Unprotected Deposit Penalty (Preview)",
      forms_and_bundles: [{ form: "N208", pages: 6 }, { bundle: "Tenancy Exhibits", pages: 18 }],
      checklist: [
        { item: "Verify scheme non-protection certificates", done: true },
        { item: "Confirm court issue fee and limitation date", done: false },
      ],
      package_hash: HASH_D,
      computed_deadline_at: "2026-12-15T16:00:00Z",
      deadline_status: "unconfirmed_candidate",
      filing_fee_minor: 33200,
      filing_fee_currency: "GBP",
      fee_authority_reference: "FEE-AUTH-PREVIEW-01",
      client_authorized_hash: HASH_D,
      client_authorized_at: "2026-11-20T12:00:00Z",
      professional_approved_hash: null,
      professional_approved_by_user_id: null,
      professional_approved_at: null,
      professional_confirmed_forum_deadline_fees: false,
      status: "client_authorized",
      submissions: [
        {
          id: "fsub-preview-1",
          revision: 1,
          filing_package_id: "fp-preview-1",
          owner_principal_id: "f1",
          matter_id: "m-1",
          action_mode: "human_required",
          action_identity: "filing-sub-preview-uncertain-1",
          package_hash: HASH_D,
          submission_channel: "verified_forum_adapter",
          submitted_by_user_id: "usr_lawyer_preview",
          receipt_reference: null,
          status: "uncertain",
          submitted_at: "2026-11-20T13:15:00Z",
          reconciled_at: null,
          reconciliation_notes: null,
        },
      ],
    },
  ];

  return {
    catalog,
    referrals,
    legalAgents,
    workOrders,
    workProducts,
    billingSettingsByAgent,
    quotes,
    invoices,
    workPlans,
    bulkReviews,
    webFindings,
    negotiationAuthorities,
    negotiationPositions,
    filingPackages,
    seq: 10,
  };
}

function parseBody(init?: RequestInit): Record<string, unknown> {
  if (!init?.body || typeof init.body !== "string") return {};
  try {
    return JSON.parse(init.body) as Record<string, unknown>;
  } catch {
    return {};
  }
}

export function createWave2MockHandler() {
  const state = createInitialState();

  return async function handleWave2Request(
    input: RequestInfo | URL,
    init?: RequestInit,
  ): Promise<Response | null> {
    const rawUrl =
      typeof input === "string"
        ? input
        : input instanceof URL
          ? input.href
          : input.url;
    const url = new URL(rawUrl, "http://preview.local");
    const path = url.pathname;
    const method = (init?.method ?? "GET").toUpperCase();

    // -----------------------------------------------------------------------
    // Grounded Legal Research
    // -----------------------------------------------------------------------
    if (method === "GET" && path === "/v1/research/jurisdictions") {
      return jsonResponse(structuredClone(state.catalog));
    }

    const researchMatch = path.match(/^\/v1\/matters\/([^/]+)\/research\/grounded$/);
    if (method === "POST" && researchMatch) {
      const matterId = decodeURIComponent(researchMatch[1]);
      const body = parseBody(init) as unknown as GroundedResearchRequest;
      const queryRaw = (body.query ?? "").trim();
      const redactions: string[] = [];
      let minimized = queryRaw;
      if (/[£$€]\s?\d[\d,.]*/.test(minimized)) {
        minimized = minimized.replace(/[£$€]\s?\d[\d,.]*/g, "[amount]");
        redactions.push("currency_amount");
      }
      if (/\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b/.test(minimized)) {
        minimized = minimized.replace(/\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b/g, "[email]");
        redactions.push("email");
      }
      const jurisdictions =
        body.jurisdictions && body.jurisdictions.length > 0
          ? body.jurisdictions
          : ["UK", "EU"];

      const hits: GroundedResearchResponse["hits"] = [
        {
          source_api: "legislation.gov.uk",
          jurisdiction: jurisdictions[0] ?? "UK",
          title: "Housing Act 2004 — Section 213 (Requirements relating to tenancy deposits) [Preview]",
          citation: "2004 c. 34, s. 213",
          url: "https://www.legislation.gov.uk/ukpga/2004/34/section/213",
          snippet:
            "Preview pointer: Any tenancy deposit paid in connection with an assured shorthold tenancy must be dealt with in accordance with an authorised scheme within 30 days.",
          provenance: "public_api",
          published_date: "2004-11-18",
          eli_uri: "http://www.legislation.gov.uk/id/ukpga/2004/34/section/213",
          verified_official_corpus: false,
        },
        {
          source_api: "eur-lex.europa.eu",
          jurisdiction: "EU",
          title: "Directive 93/13/EEC on unfair terms in consumer contracts [Preview]",
          citation: "CELEX:31993L0013",
          url: "https://eur-lex.europa.eu/eli/dir/1993/13/oj",
          snippet:
            "Preview pointer: Contractual terms not individually negotiated are regarded as unfair if they cause a significant imbalance to the detriment of the consumer.",
          provenance: "public_api",
          published_date: "1993-04-05",
          eli_uri: "http://data.europa.eu/eli/dir/1993/13/oj",
          verified_official_corpus: false,
        },
      ];

      if (body.include_web_grounding) {
        hits.push({
          source_api: "google_search_grounding",
          jurisdiction: jurisdictions[0] ?? "UK",
          title: "GOV.UK — Tenancy deposit protection overview [Preview Web Grounded]",
          citation: "GOV.UK guidance (preview)",
          url: "https://www.gov.uk/tenancy-deposit-protection",
          snippet:
            "Preview web-grounded pointer: Landlords must put a tenancy deposit in a government-approved scheme within 30 days of receiving it.",
          provenance: "web_grounded",
          published_date: "2026-01-15",
          eli_uri: null,
          verified_official_corpus: false,
        });
      }

      const adapterStatuses: Record<string, string> = {};
      for (const j of jurisdictions) adapterStatuses[j] = "ok";
      adapterStatuses.google_search_grounding = body.include_web_grounding
        ? "ok"
        : "available";

      const response: GroundedResearchResponse = {
        matter_id: matterId,
        status: "completed",
        minimized_query: minimized || body.topic || "residential tenancy deposit statutory deadline",
        redactions,
        jurisdictions,
        hits,
        deadline_hints: [
          {
            jurisdiction: "UK",
            rule_name: "Tenancy deposit protection & prescribed information",
            deadline_days: 30,
            summary:
              "Preview non-binding hint: Landlords in England & Wales generally have 30 days from receipt to protect an AST deposit and serve prescribed information.",
            severity: "high",
            statute_citation: "Housing Act 2004, s.213",
            non_binding: true,
          },
          {
            jurisdiction: "US-CA",
            rule_name: "Residential security deposit return & itemized statement",
            deadline_days: 21,
            summary:
              "Preview non-binding hint: California landlords generally have 21 calendar days after move-out to return a security deposit or provide an itemized statement.",
            severity: "medium",
            statute_citation: "Cal. Civ. Code § 1950.5",
            non_binding: true,
          },
        ],
        provenance_summary: {
          public_api: hits.filter((h) => h.provenance === "public_api").length,
          web_grounded: hits.filter((h) => h.provenance === "web_grounded").length,
        },
        adapter_statuses: adapterStatuses,
        eu_us_legal_adapters_enabled: true,
        web_grounding_enabled: true,
        verified_official_corpus: false,
        non_binding_notice: PREVIEW_RESEARCH_NOTICE,
      };
      return jsonResponse(response);
    }

    // -----------------------------------------------------------------------
    // Referrals
    // -----------------------------------------------------------------------
    if (method === "GET" && path === "/v1/referrals") {
      const role = url.searchParams.get("role") ?? "all";
      const clientList = state.referrals.filter((r) => r.matter_id === "m-1");
      const outgoingList = state.referrals.filter((r) => r.referring_profile_id === "p1");
      const incomingList = state.referrals.filter((r) => r.receiving_profile_id === "p1");
      return jsonResponse({
        client_referrals: role === "all" || role === "client" ? structuredClone(clientList) : [],
        outgoing_referrals:
          role === "all" || role === "outgoing" ? structuredClone(outgoingList) : [],
        incoming_referrals:
          role === "all" || role === "incoming" ? structuredClone(incomingList) : [],
        referrals: structuredClone(state.referrals),
      });
    }

    if (method === "POST" && path === "/v1/referrals") {
      const body = parseBody(init);
      const nowIso = new Date().toISOString();
      const id = `ref-preview-${++state.seq}`;
      const record: ReferralRecord = {
        id,
        referring_profile_id: String(body.referring_profile_id ?? "p1"),
        referring_display_name: "Hale & Okafor Housing Desk (Preview)",
        receiving_profile_id: String(body.receiving_profile_id ?? "p4"),
        receiving_display_name: "Carver Employment Chambers (Preview)",
        connection_id: "cn2",
        matter_id: String(body.matter_id ?? "m-1"),
        state: body.save_as_draft ? "draft" : "awaiting_client_approval",
        revision: 1,
        package_hash: HASH_C,
        approved_payload: {
          confirmed_fact_keys: Array.isArray(body.fact_keys) ? (body.fact_keys as string[]) : [],
          summary: String(body.summary ?? ""),
          reason: String(body.reason ?? ""),
        },
        client_approved_at: null,
        sent_at: null,
        decided_at: null,
        decision_reason_code: null,
        withdrawn_at: null,
        expires_at: "2026-12-30T10:00:00Z",
        created_at: nowIso,
        updated_at: nowIso,
        viewer_role: "referring_lawyer",
        replayed: false,
        is_engagement: false,
      };
      state.referrals.unshift(record);
      return jsonResponse(structuredClone(record), 201);
    }

    const referralActionMatch = path.match(
      /^\/v1\/referrals\/([^/]+)\/(client-approve|client-decline|decide|withdraw)$/,
    );
    if (method === "POST" && referralActionMatch) {
      const refId = decodeURIComponent(referralActionMatch[1]);
      const action = referralActionMatch[2];
      const body = parseBody(init);
      const found = state.referrals.find((r) => r.id === refId);
      if (!found) return jsonResponse({ message: "Referral not found" }, 404);
      const nowIso = new Date().toISOString();
      found.revision += 1;
      found.updated_at = nowIso;
      if (action === "client-approve") {
        found.state = "sent";
        found.client_approved_at = nowIso;
        found.sent_at = nowIso;
      } else if (action === "client-decline") {
        found.state = "declined";
        found.decided_at = nowIso;
        found.decision_reason_code = String(body.reason_code ?? "client_declined");
      } else if (action === "decide") {
        found.state = body.decision === "accept" ? "accepted" : "declined";
        found.decided_at = nowIso;
        found.decision_reason_code = String(body.reason_code ?? "accepted_for_review");
      } else if (action === "withdraw") {
        found.state = "withdrawn";
        found.withdrawn_at = nowIso;
        found.decision_reason_code = String(body.reason_code ?? "withdrawn");
      }
      return jsonResponse(structuredClone(found));
    }

    const referralGetMatch = path.match(/^\/v1\/referrals\/([^/]+)$/);
    if (method === "GET" && referralGetMatch) {
      const refId = decodeURIComponent(referralGetMatch[1]);
      const found = state.referrals.find((r) => r.id === refId);
      return found
        ? jsonResponse(structuredClone(found))
        : jsonResponse({ message: "Referral not found" }, 404);
    }

    // -----------------------------------------------------------------------
    // Firm Legal Agents, Work Orders & Work Products
    // -----------------------------------------------------------------------
    if (method === "GET" && path === "/v1/legal-agents") {
      const profileId = url.searchParams.get("profile_id");
      const list = profileId
        ? state.legalAgents.filter((a) => a.profile_id === profileId)
        : state.legalAgents;
      return jsonResponse(structuredClone(list));
    }

    if (method === "POST" && path === "/v1/legal-agents/provision") {
      const body = parseBody(init);
      const id = `la-preview-${++state.seq}`;
      const created: LegalAgentCard = {
        ...state.legalAgents[2],
        id,
        agent_id: `ag-${id}`,
        profile_id: String(body.profile_id ?? "p1"),
        task_type: "citation_check",
        display_name: "Citation Verification Specialist (Preview)",
        capability_state: "draft",
        task_type_state: "draft",
        enabled_scopes: [],
        status: "active",
      };
      state.legalAgents.push(created);
      return jsonResponse([structuredClone(created)], 201);
    }

    const agentPauseMatch = path.match(/^\/v1\/legal-agents\/([^/]+)\/(pause|resume)$/);
    if (method === "POST" && agentPauseMatch) {
      const instanceId = decodeURIComponent(agentPauseMatch[1]);
      const action = agentPauseMatch[2];
      const found = state.legalAgents.find((a) => a.id === instanceId);
      if (!found) return jsonResponse({ message: "Legal agent not found" }, 404);
      found.status = action === "pause" ? "paused" : "active";
      found.paused_at = action === "pause" ? new Date().toISOString() : null;
      return jsonResponse(structuredClone(found));
    }

    if (method === "GET" && path === "/v1/legal-work-orders") {
      const matterId = url.searchParams.get("matter_id");
      const list = matterId
        ? state.workOrders.filter((o) => o.matter_id === matterId)
        : state.workOrders;
      return jsonResponse(structuredClone(list));
    }

    if (method === "POST" && path === "/v1/legal-work-orders") {
      const body = parseBody(init);
      const id = `wo-preview-${++state.seq}`;
      const created: LegalWorkOrder = {
        ...state.workOrders[0],
        id,
        revision: 1,
        legal_agent_instance_id: String(body.target_instance_id ?? "la-research-1"),
        task_type: String(body.task_type ?? "legal_research"),
        matter_id: String(body.matter_id ?? "m-1"),
        instruction: String(body.instruction ?? ""),
        represented_party: String(body.represented_party ?? "Client"),
        jurisdiction: String(body.jurisdiction ?? "England & Wales"),
        source_scope: String(body.source_scope ?? "official"),
        desired_output: String(body.desired_output ?? "legal_memo"),
        idempotency_key: String(body.idempotency_key ?? id),
        state: "working",
        completed_at: null,
        clarifications: [],
        work_product_id: null,
        latest_work_product_id: null,
        work_product_ids: [],
      };
      state.workOrders.unshift(created);
      return jsonResponse(structuredClone(created), 201);
    }

    const orderActionMatch = path.match(
      /^\/v1\/legal-work-orders\/([^/]+)\/(cancel|clarifications)$/,
    );
    if (method === "POST" && orderActionMatch) {
      const orderId = decodeURIComponent(orderActionMatch[1]);
      const action = orderActionMatch[2];
      const body = parseBody(init);
      const found = state.workOrders.find((o) => o.id === orderId);
      if (!found) return jsonResponse({ message: "Work order not found" }, 404);
      const nowIso = new Date().toISOString();
      found.revision += 1;
      if (action === "cancel") {
        found.state = "cancelled";
        found.cancelled_at = nowIso;
        found.budget_reserved_cost_usd_nanos = 0;
        found.budget_reserved_tokens = 0;
      } else {
        found.clarifications.push({
          id: `cl-${++state.seq}`,
          round: found.clarifications.length + 1,
          direction: "answer",
          text: String(body.text ?? ""),
          recorded_at: nowIso,
        });
        found.state = "working";
      }
      return jsonResponse(structuredClone(found));
    }

    const orderGetMatch = path.match(/^\/v1\/legal-work-orders\/([^/]+)$/);
    if (method === "GET" && orderGetMatch) {
      const orderId = decodeURIComponent(orderGetMatch[1]);
      const found = state.workOrders.find((o) => o.id === orderId);
      return found
        ? jsonResponse(structuredClone(found))
        : jsonResponse({ message: "Work order not found" }, 404);
    }

    const productDocxMatch = path.match(/^\/v1\/legal-work-products\/([^/]+)\/export-docx$/);
    if (method === "GET" && productDocxMatch) {
      const productId = decodeURIComponent(productDocxMatch[1]);
      return new Response(
        `Preview DOCX redline placeholder for ${productId}`,
        {
          status: 200,
          headers: {
            "Content-Type":
              "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "Content-Disposition": `attachment; filename="preview-${productId}.docx"`,
            "X-Work-Product-Proposed-Only": "true",
          },
        },
      );
    }

    const productGetMatch = path.match(/^\/v1\/legal-work-products\/([^/]+)$/);
    if (method === "GET" && productGetMatch) {
      const productId = decodeURIComponent(productGetMatch[1]);
      const found = state.workProducts[productId];
      return found
        ? jsonResponse(structuredClone(found))
        : jsonResponse({ message: "Work product not found" }, 404);
    }

    // -----------------------------------------------------------------------
    // Billing Settings, Quotes & Invoices
    // -----------------------------------------------------------------------
    const settingsMatch = path.match(/^\/v1\/billing\/settings\/([^/]+)$/);
    if (settingsMatch) {
      const agentId = decodeURIComponent(settingsMatch[1]);
      const current: BillingSettings =
        state.billingSettingsByAgent[agentId] ?? {
          agent_id: agentId,
          enabled: false,
          payment_step: "manual",
          payment_instructions: "",
          terms_version: "v1",
          default_terms: "",
          default_cancellation_terms: "",
          default_due_days: 14,
          max_payment_reminders: 3,
          revision: 1,
        };
      if (method === "GET") {
        return jsonResponse(structuredClone(current));
      }
      if (method === "PUT") {
        const body = parseBody(init);
        const updated: BillingSettings = {
          ...current,
          enabled: Boolean(body.enabled ?? current.enabled),
          payment_step: String(body.payment_step ?? current.payment_step),
          payment_instructions: String(body.payment_instructions ?? current.payment_instructions),
          terms_version: String(body.terms_version ?? current.terms_version),
          default_terms: String(body.default_terms ?? current.default_terms),
          default_cancellation_terms: String(
            body.default_cancellation_terms ?? current.default_cancellation_terms,
          ),
          default_due_days: Number(body.default_due_days ?? current.default_due_days),
          max_payment_reminders: Number(
            body.max_payment_reminders ?? current.max_payment_reminders,
          ),
          revision: current.revision + 1,
        };
        state.billingSettingsByAgent[agentId] = updated;
        return jsonResponse(structuredClone(updated));
      }
    }

    if (method === "GET" && path === "/v1/quotes") {
      const matterId = url.searchParams.get("matter_id");
      const statusFilter = url.searchParams.get("status");
      const list = state.quotes.filter((q) => {
        if (matterId && q.matter_id !== matterId) return false;
        if (statusFilter && q.status !== statusFilter) return false;
        return true;
      });
      return jsonResponse({ quotes: structuredClone(list) });
    }

    if (method === "POST" && path === "/v1/quotes") {
      const body = parseBody(init);
      const id = `q-preview-${++state.seq}`;
      const nowIso = new Date().toISOString();
      const created: QuoteView = {
        id,
        matter_id: String(body.matter_id ?? "m-1"),
        client_user_id: "usr_client_preview",
        payee_agent_id: String(body.payee_agent_id ?? "r1"),
        payee_display_name: "Hale & Okafor Housing Desk",
        payee_handle: "hale-okafor-housing",
        follows_quote_id: null,
        status: "awaiting_approval",
        current_revision: 1,
        current_hash: HASH_D,
        open_for_acceptance: false,
        approved_revision: null,
        approved_at: null,
        sent_at: null,
        accepted_at: null,
        declined_at: null,
        withdrawn_at: null,
        expired_at: null,
        drafted_by_agent: Boolean(body.drafted_by_agent),
        payment_step: "manual",
        payment_instructions: state.billingSettingsByAgent.r1.payment_instructions,
        notices: PREVIEW_NOTICES,
        revision: {
          id: `qr-${id}`,
          revision: 1,
          quote_hash: HASH_D,
          quoted_work_title: String(body.quoted_work_title ?? "Preview Quote"),
          quoted_work_description: String(body.quoted_work_description ?? ""),
          inclusions: Array.isArray(body.inclusions) ? (body.inclusions as string[]) : [],
          exclusions: Array.isArray(body.exclusions) ? (body.exclusions as string[]) : [],
          total_minor: Number(body.total_minor ?? 10000),
          currency: String(body.currency ?? "GBP"),
          tax_lines: Array.isArray(body.tax_lines)
            ? (body.tax_lines as QuoteView["revision"]["tax_lines"])
            : [],
          terms: String(body.terms ?? ""),
          terms_version: (body.terms_version as string | null) ?? "v1",
          cancellation_terms: (body.cancellation_terms as string | null) ?? null,
          payment_due_days: Number(body.payment_due_days ?? 14),
          expires_at: String(body.expires_at ?? "2026-12-30T17:00:00Z"),
          work_plan_id: null,
          work_plan_revision: null,
          uses_legal_agents: Boolean(body.uses_legal_agents),
          drafted_by_agent: Boolean(body.drafted_by_agent),
          internal_estimate_minor:
            typeof body.internal_estimate_minor === "number" ? body.internal_estimate_minor : null,
          created_at: nowIso,
        },
        created_at: nowIso,
      };
      state.quotes.unshift(created);
      return jsonResponse(structuredClone(created), 201);
    }

    const quoteActionMatch = path.match(
      /^\/v1\/quotes\/([^/]+)\/(revisions|approve|send|reject|withdraw|accept|decline)$/,
    );
    if (method === "POST" && quoteActionMatch) {
      const quoteId = decodeURIComponent(quoteActionMatch[1]);
      const action = quoteActionMatch[2];
      const body = parseBody(init);
      const found = state.quotes.find((q) => q.id === quoteId);
      if (!found) return jsonResponse({ message: "Quote not found" }, 404);
      const nowIso = new Date().toISOString();

      if (action === "revisions") {
        const nextRev = found.current_revision + 1;
        found.current_revision = nextRev;
        found.status = "awaiting_approval";
        found.open_for_acceptance = false;
        found.revision = {
          ...found.revision,
          revision: nextRev,
          quoted_work_title: String(body.quoted_work_title ?? found.revision.quoted_work_title),
          quoted_work_description: String(
            body.quoted_work_description ?? found.revision.quoted_work_description,
          ),
          total_minor: Number(body.total_minor ?? found.revision.total_minor),
          currency: String(body.currency ?? found.revision.currency),
          terms: String(body.terms ?? found.revision.terms),
        };
        return jsonResponse(structuredClone(found));
      }
      if (action === "approve") {
        found.approved_revision = found.current_revision;
        found.approved_at = nowIso;
        if (body.send_immediately) {
          found.status = "sent";
          found.sent_at = nowIso;
          found.open_for_acceptance = true;
        } else {
          found.status = "approved";
        }
        return jsonResponse({
          approval_id: `appr-${++state.seq}`,
          decision: "approved",
          quote: structuredClone(found),
        });
      }
      if (action === "send") {
        found.status = "sent";
        found.sent_at = nowIso;
        found.open_for_acceptance = true;
        return jsonResponse(structuredClone(found));
      }
      if (action === "reject") {
        found.status = "rejected";
        found.open_for_acceptance = false;
        return jsonResponse({
          approval_id: `rej-${++state.seq}`,
          decision: "rejected",
          reason: (body.reason as string | null) ?? null,
          quote: structuredClone(found),
        });
      }
      if (action === "withdraw") {
        found.status = "withdrawn";
        found.withdrawn_at = nowIso;
        found.open_for_acceptance = false;
        return jsonResponse(structuredClone(found));
      }
      if (action === "decline") {
        found.status = "declined";
        found.declined_at = nowIso;
        found.open_for_acceptance = false;
        return jsonResponse(structuredClone(found));
      }
      if (action === "accept") {
        found.status = "accepted";
        found.accepted_at = nowIso;
        found.open_for_acceptance = false;
        const seqNum = state.invoices.length + 1;
        const newInvoice: InvoiceView = {
          ...state.invoices[0],
          id: `inv-preview-${++state.seq}`,
          invoice_number: `INV-PREVIEW-${String(seqNum).padStart(4, "0")}`,
          sequence_number: seqNum,
          quote_id: found.id,
          quote_revision: found.current_revision,
          quote_hash: found.current_hash,
          acceptance_id: `acc-${state.seq}`,
          matter_id: found.matter_id,
          quoted_work_title: found.revision.quoted_work_title,
          quoted_work_summary: found.revision.quoted_work_description,
          total_minor: found.revision.total_minor,
          currency: found.revision.currency,
          tax_lines: structuredClone(found.revision.tax_lines),
          status: "issued",
          payment_state: "unpaid",
          work_hold_state: "held",
          issued_at: nowIso,
          due_at: new Date(
            Date.now() + found.revision.payment_due_days * 86_400_000,
          ).toISOString(),
          paid_at: null,
          payment: null,
          refunds: [],
          disputes: [],
        };
        state.invoices.unshift(newInvoice);
        return jsonResponse({
          acceptance: {
            id: newInvoice.acceptance_id,
            quote_id: found.id,
            revision: found.current_revision,
            quote_hash: found.current_hash,
            matter_id: found.matter_id,
            accepted_at: nowIso,
          },
          quote: structuredClone(found),
          invoice: structuredClone(newInvoice),
        });
      }
    }

    const quoteGetMatch = path.match(/^\/v1\/quotes\/([^/]+)$/);
    if (method === "GET" && quoteGetMatch) {
      const quoteId = decodeURIComponent(quoteGetMatch[1]);
      const found = state.quotes.find((q) => q.id === quoteId);
      return found
        ? jsonResponse(structuredClone(found))
        : jsonResponse({ message: "Quote not found" }, 404);
    }

    if (method === "GET" && path === "/v1/invoices") {
      const matterId = url.searchParams.get("matter_id");
      const statusFilter = url.searchParams.get("status");
      const list = state.invoices.filter((inv) => {
        if (matterId && inv.matter_id !== matterId) return false;
        if (statusFilter && inv.status !== statusFilter) return false;
        return true;
      });
      return jsonResponse({ invoices: structuredClone(list) });
    }

    const invoiceDocMatch = path.match(/^\/v1\/invoices\/([^/]+)\/(document|receipt)$/);
    if (method === "GET" && invoiceDocMatch) {
      const invoiceId = decodeURIComponent(invoiceDocMatch[1]);
      const endpoint = invoiceDocMatch[2];
      const inv = state.invoices.find((i) => i.id === invoiceId);
      if (!inv) return jsonResponse({ message: "Invoice not found" }, 404);
      const format = url.searchParams.get("format") ?? (endpoint === "receipt" ? "html" : "json");
      const kind = endpoint === "receipt" ? "receipt" : (url.searchParams.get("kind") ?? "invoice");
      const formattedTotal = formatMinorCurrency(inv.total_minor, inv.currency);
      if (format === "json") {
        const doc: InvoiceDocumentPayload = {
          document_kind: kind === "receipt" ? "receipt" : "invoice",
          invoice_id: inv.id,
          invoice_number: inv.invoice_number,
          status: inv.status,
          issued_at: inv.issued_at,
          due_at: inv.due_at,
          paid_at: inv.paid_at,
          payer_display_name: inv.payer_display_name,
          payee_display_name: inv.payee_display_name,
          payee_handle: inv.payee_handle,
          quoted_work_title: inv.quoted_work_title,
          quoted_work_summary: inv.quoted_work_summary,
          quote_revision: inv.quote_revision,
          quote_hash: inv.quote_hash,
          total_minor: inv.total_minor,
          currency: inv.currency,
          formatted_total: formattedTotal,
          tax_lines: structuredClone(inv.tax_lines),
          platform_fee_minor: inv.platform_fee_minor,
          payment_step: inv.payment_step,
          payment_instructions: inv.payment_instructions,
          payment: structuredClone(inv.payment),
          refunded_total_minor: inv.refunded_total_minor,
          refunds: structuredClone(inv.refunds),
          notices: PREVIEW_NOTICES,
        };
        return jsonResponse(doc);
      }
      const textBody = `${kind.toUpperCase()} ${inv.invoice_number}\nPayee: ${inv.payee_display_name}\nWork: ${inv.quoted_work_title}\nTotal: ${formattedTotal}\nStatus: ${inv.status}\n(Preview document)`;
      return new Response(
        format === "html" ? `<!doctype html><pre>${textBody}</pre>` : textBody,
        {
          status: 200,
          headers: {
            "Content-Type": format === "html" ? "text/html; charset=utf-8" : "text/plain; charset=utf-8",
          },
        },
      );
    }

    const invoiceDisputeResolveMatch = path.match(
      /^\/v1\/invoices\/([^/]+)\/disputes\/([^/]+)\/resolve$/,
    );
    if (method === "POST" && invoiceDisputeResolveMatch) {
      const invoiceId = decodeURIComponent(invoiceDisputeResolveMatch[1]);
      const disputeId = decodeURIComponent(invoiceDisputeResolveMatch[2]);
      const body = parseBody(init);
      const inv = state.invoices.find((i) => i.id === invoiceId);
      const dispute = inv?.disputes.find((d) => d.id === disputeId);
      if (!inv || !dispute) return jsonResponse({ message: "Dispute not found" }, 404);
      const nowIso = new Date().toISOString();
      dispute.status = String(body.status ?? "resolved") as typeof dispute.status;
      dispute.resolution_note = String(body.resolution_note ?? "");
      dispute.resolved_at = nowIso;
      return jsonResponse({
        id: dispute.id,
        invoice_id: inv.id,
        status: dispute.status,
        resolution_note: dispute.resolution_note,
        resolved_at: dispute.resolved_at,
      });
    }

    const invoiceActionMatch = path.match(
      /^\/v1\/invoices\/([^/]+)\/(confirm-payment|void|refunds|disputes)$/,
    );
    if (method === "POST" && invoiceActionMatch) {
      const invoiceId = decodeURIComponent(invoiceActionMatch[1]);
      const action = invoiceActionMatch[2];
      const body = parseBody(init);
      const inv = state.invoices.find((i) => i.id === invoiceId);
      if (!inv) return jsonResponse({ message: "Invoice not found" }, 404);
      const nowIso = new Date().toISOString();

      if (action === "confirm-payment") {
        const payId = `pay-${++state.seq}`;
        inv.status = "paid";
        inv.payment_state = "paid";
        inv.paid_at = nowIso;
        inv.work_hold_state = "released";
        inv.work_released_at = nowIso;
        inv.payment = {
          id: payId,
          payment_step: "manual",
          amount_minor: Number(body.amount_minor ?? inv.total_minor),
          currency: String(body.currency ?? inv.currency),
          payment_reference: String(body.payment_reference ?? "PREVIEW-REF"),
          recorded_by_display_name: "Hale & Okafor Billing Desk",
          recorded_at: nowIso,
        };
        return jsonResponse({ payment_id: payId, invoice: structuredClone(inv) });
      }
      if (action === "void") {
        inv.status = "void";
        inv.voided_at = nowIso;
        inv.void_reason = String(body.reason ?? "Voided in preview");
        inv.work_hold_state = "stopped";
        return jsonResponse({ invoice: structuredClone(inv), reissued_invoice: null });
      }
      if (action === "refunds") {
        const refundAmount = Number(body.amount_minor ?? 0);
        const refund = {
          id: `rfnd-${++state.seq}`,
          invoice_id: inv.id,
          amount_minor: refundAmount,
          currency: String(body.currency ?? inv.currency),
          reason: String(body.reason ?? "Preview refund"),
          reason_code: String(body.reason_code ?? "payee_decision"),
          refund_reference: String(body.refund_reference ?? "PREVIEW-RFND"),
          recorded_by_display_name: "Hale & Okafor Billing Desk",
          recorded_at: nowIso,
        };
        inv.refunds.push(refund);
        inv.refunded_total_minor += refundAmount;
        inv.status = inv.refunded_total_minor >= inv.total_minor ? "refunded" : "partly_refunded";
        return jsonResponse({ refund, invoice: structuredClone(inv) });
      }
      if (action === "disputes") {
        const created = {
          id: `disp-${++state.seq}`,
          invoice_id: inv.id,
          reason: String(body.reason ?? ""),
          status: "open" as const,
          resolution_note: null,
          resolved_at: null,
          created_at: nowIso,
        };
        inv.disputes.push(created);
        return jsonResponse({
          id: created.id,
          invoice_id: inv.id,
          reason: created.reason,
          status: created.status,
          created_at: created.created_at,
        });
      }
    }

    const invoiceGetMatch = path.match(/^\/v1\/invoices\/([^/]+)$/);
    if (method === "GET" && invoiceGetMatch) {
      const invoiceId = decodeURIComponent(invoiceGetMatch[1]);
      const found = state.invoices.find((i) => i.id === invoiceId);
      return found
        ? jsonResponse(structuredClone(found))
        : jsonResponse({ message: "Invoice not found" }, 404);
    }

    // -----------------------------------------------------------------------
    // Work Plans & Internal Cost Estimates (/v1/legal-work-plans*)
    // -----------------------------------------------------------------------
    if (method === "GET" && path === "/v1/legal-work-plans") {
      const matterId = url.searchParams.get("matter_id");
      const list = matterId
        ? state.workPlans.filter((p) => p.matter_id === matterId)
        : state.workPlans;
      return jsonResponse(structuredClone(list));
    }

    if (method === "POST" && path === "/v1/legal-work-plans") {
      const body = parseBody(init);
      const id = `wpn-preview-${++state.seq}`;
      const rawSteps = Array.isArray(body.steps) ? (body.steps as Array<Record<string, unknown>>) : [];
      const steps: LegalWorkPlanStep[] = rawSteps.map((s, idx) => ({
        id: `wps-preview-${++state.seq}`,
        work_plan_id: id,
        step_order: idx + 1,
        task_type: String(s.task_type ?? "legal_research"),
        instruction: String(s.instruction ?? ""),
        desired_output: String(s.desired_output ?? "legal_memo"),
        source_scope: String(s.source_scope ?? "official"),
        relevant_dates: (s.relevant_dates as Record<string, unknown>) ?? {},
        input_scope_refs: (s.input_scope_refs as Record<string, unknown>) ?? {},
        depends_on_step_ids: [],
        cost_label: "firm_internal_cost",
        estimated_cost_minor: 65,
        estimated_duration_seconds: 120,
        requires_payment_before_start: Boolean(
          s.requires_payment_before_start ?? body.requires_payment_before_start ?? false,
        ),
        quote_id: (s.quote_id as string | null) ?? (body.quote_id as string | null) ?? null,
        invoice_id: (s.invoice_id as string | null) ?? (body.invoice_id as string | null) ?? null,
        work_order_id: null,
        work_product_id: null,
        status: "pending",
        blocked_reason: null,
      }));
      const plan: LegalWorkPlan = {
        id,
        revision: 1,
        owner_principal_id: "f1",
        profile_id: String(body.profile_id ?? "p1"),
        professional_agent_id: "r1",
        matter_id: String(body.matter_id ?? "m-1"),
        title: String(body.title ?? "Preview Work Plan"),
        jurisdiction: String(body.jurisdiction ?? "England & Wales"),
        represented_party: String(body.represented_party ?? "Client"),
        status: "draft",
        cost_label: "firm_internal_cost",
        currency: String(body.currency ?? "USD").toUpperCase(),
        estimated_cost_minor: steps.reduce((acc, s) => acc + s.estimated_cost_minor, 0),
        estimated_duration_seconds: steps.reduce((acc, s) => acc + s.estimated_duration_seconds, 0),
        is_client_price: false,
        grants_authority: false,
        readable_by_legal_agents: false,
        requires_payment_before_start: Boolean(body.requires_payment_before_start),
        quote_id: (body.quote_id as string | null) ?? null,
        invoice_id: (body.invoice_id as string | null) ?? null,
        quoted_step_count:
          typeof body.quoted_step_count === "number" ? body.quoted_step_count : null,
        paused_at: null,
        cancelled_at: null,
        state_reason: null,
        steps,
      };
      state.workPlans.unshift(plan);
      return jsonResponse(structuredClone(plan), 201);
    }

    const planBillingMatch = path.match(/^\/v1\/legal-work-plans\/([^/]+)\/billing-estimate$/);
    if (method === "GET" && planBillingMatch) {
      const planId = decodeURIComponent(planBillingMatch[1]);
      const plan = state.workPlans.find((p) => p.id === planId);
      if (!plan) return jsonResponse({ message: "Work plan not found" }, 404);
      return jsonResponse({
        work_plan_id: plan.id,
        work_plan_revision: plan.revision,
        matter_id: plan.matter_id,
        cost_label: "firm_internal_cost",
        is_client_price: false,
        creates_or_sends_quote: false,
        currency: plan.currency,
        estimated_cost_minor: plan.estimated_cost_minor,
        estimated_duration_seconds: plan.estimated_duration_seconds,
        step_estimates: plan.steps.map((s) => ({
          step_id: s.id,
          step_order: s.step_order,
          task_type: s.task_type,
          cost_label: "firm_internal_cost",
          estimated_cost_minor: s.estimated_cost_minor,
          estimated_duration_seconds: s.estimated_duration_seconds,
        })),
      });
    }

    const planStepStartMatch = path.match(
      /^\/v1\/legal-work-plans\/([^/]+)\/steps\/([^/]+)\/start$/,
    );
    if (method === "POST" && planStepStartMatch) {
      const planId = decodeURIComponent(planStepStartMatch[1]);
      const stepId = decodeURIComponent(planStepStartMatch[2]);
      const body = parseBody(init);
      if (body.caller_is_legal_agent) {
        return jsonResponse({ message: "Legal agents may never start work plan steps." }, 403);
      }
      const plan = state.workPlans.find((p) => p.id === planId);
      const step = plan?.steps.find((s) => s.id === stepId);
      if (!plan || !step) return jsonResponse({ message: "Work plan step not found" }, 404);
      if (plan.status === "paused" || plan.status === "cancelled") {
        return jsonResponse({ message: `Cannot start step while work plan is '${plan.status}'.` }, 409);
      }
      const woId = `wo-step-${++state.seq}`;
      const dtId = `dt-step-${state.seq}`;
      step.status = "running";
      step.work_order_id = woId;
      step.blocked_reason = null;
      if (plan.status === "draft") plan.status = "active";
      plan.revision += 1;
      return jsonResponse({
        work_plan_id: plan.id,
        work_plan_status: plan.status,
        step: structuredClone(step),
        work_order_id: woId,
        durable_task_id: dtId,
      });
    }

    const planStateMatch = path.match(/^\/v1\/legal-work-plans\/([^/]+)\/(pause|cancel)$/);
    if (method === "POST" && planStateMatch) {
      const planId = decodeURIComponent(planStateMatch[1]);
      const action = planStateMatch[2];
      const body = parseBody(init);
      const plan = state.workPlans.find((p) => p.id === planId);
      if (!plan) return jsonResponse({ message: "Work plan not found" }, 404);
      const nowIso = new Date().toISOString();
      plan.revision += 1;
      plan.state_reason = String(body.reason ?? "requested_by_firm");
      if (action === "pause") {
        plan.status = "paused";
        plan.paused_at = nowIso;
      } else {
        plan.status = "cancelled";
        plan.cancelled_at = nowIso;
        for (const s of plan.steps) {
          if (s.status !== "completed") s.status = "cancelled";
        }
      }
      return jsonResponse(structuredClone(plan));
    }

    const planGetMatch = path.match(/^\/v1\/legal-work-plans\/([^/]+)$/);
    if (method === "GET" && planGetMatch) {
      const planId = decodeURIComponent(planGetMatch[1]);
      const plan = state.workPlans.find((p) => p.id === planId);
      return plan
        ? jsonResponse(structuredClone(plan))
        : jsonResponse({ message: "Work plan not found" }, 404);
    }

    // -----------------------------------------------------------------------
    // M9 Bulk Review (/v1/legal-bulk-reviews*)
    // -----------------------------------------------------------------------
    if (method === "POST" && path === "/v1/legal-bulk-reviews") {
      const body = parseBody(init);
      const id = `br-preview-${++state.seq}`;
      const docIds = Array.isArray(body.document_ids)
        ? (body.document_ids as string[]).map(String)
        : ["doc-1"];
      const totalStages = Number(body.total_stages ?? 1);
      const docs: BulkReviewDocumentCoverage[] = docIds.map((docId, idx) => ({
        id: `brc-${++state.seq}`,
        bulk_review_set_id: id,
        document_id: docId,
        document_version_id: `dv-${idx + 1}`,
        document_sha256: HASH_B,
        stage_number: Math.min(totalStages, Math.floor((idx * totalStages) / docIds.length) + 1),
        coverage_status: "unread",
        is_sampled: Boolean(body.is_sampled),
        findings_summary: {},
        failure_reason: null,
      }));
      const created: BulkReviewSet = {
        id,
        revision: 1,
        owner_principal_id: "f1",
        profile_id: String(body.profile_id ?? "p1"),
        matter_id: String(body.matter_id ?? "m-1"),
        work_order_id: (body.work_order_id as string | null) ?? null,
        title: String(body.title ?? "Preview Bulk Review Set"),
        set_version: 1,
        set_hash: HASH_A,
        screening_id: "scr1",
        substantive_consent_id: "sc-1",
        total_documents: docs.length,
        total_stages: totalStages,
        approved_stages: 0,
        current_stage: 0,
        stage_budget_minor: Number(body.stage_budget_minor ?? 0),
        estimated_cost_minor: 120 + docs.length * 15,
        estimated_duration_seconds: 300 + docs.length * 30,
        cost_label: "firm_internal_cost",
        is_sampled: Boolean(body.is_sampled),
        sampling_label: (body.sampling_label as string | null) ?? null,
        conclusion_allowed: false,
        set_conclusion: null,
        status: "draft",
        max_delegation_depth: 0,
        documents: docs,
        coverage_counts: { read: 0, partial: 0, failed: 0, unread: docs.length },
      };
      state.bulkReviews.unshift(created);
      return jsonResponse(structuredClone(created), 201);
    }

    const bulkStageMatch = path.match(/^\/v1\/legal-bulk-reviews\/([^/]+)\/approve-stage$/);
    if (method === "POST" && bulkStageMatch) {
      const setId = decodeURIComponent(bulkStageMatch[1]);
      const body = parseBody(init);
      const found = state.bulkReviews.find((b) => b.id === setId);
      if (!found) return jsonResponse({ message: "Bulk review set not found" }, 404);
      const inc = Number(body.stages_to_approve ?? 1);
      found.approved_stages = Math.min(found.total_stages, found.approved_stages + inc);
      found.current_stage = Math.max(found.current_stage, 1);
      found.status = "in_progress";
      found.revision += 1;
      return jsonResponse(structuredClone(found));
    }

    const bulkCovMatch = path.match(
      /^\/v1\/legal-bulk-reviews\/([^/]+)\/documents\/([^/]+)\/coverage$/,
    );
    if (method === "POST" && bulkCovMatch) {
      const setId = decodeURIComponent(bulkCovMatch[1]);
      const docId = decodeURIComponent(bulkCovMatch[2]);
      const body = parseBody(init);
      const found = state.bulkReviews.find((b) => b.id === setId);
      const doc = found?.documents?.find((d) => d.document_id === docId);
      if (!found || !doc) return jsonResponse({ message: "Bulk review document not found" }, 404);
      doc.coverage_status = String(body.coverage_status ?? "read") as BulkCoverageStatus;
      doc.failure_reason = (body.failure_reason as string | null) ?? null;
      if (body.findings_summary && typeof body.findings_summary === "object") {
        doc.findings_summary = body.findings_summary as Record<string, unknown>;
      }
      const counts = { unread: 0, read: 0, partial: 0, failed: 0 };
      for (const d of found.documents ?? []) counts[d.coverage_status] += 1;
      found.coverage_counts = counts;
      found.conclusion_allowed = !found.is_sampled && counts.read === found.total_documents;
      found.revision += 1;
      return jsonResponse({
        bulk_review_set: structuredClone({
          ...found,
          documents: undefined,
          coverage_counts: undefined,
        }),
        document_coverage: structuredClone(doc),
      });
    }

    const bulkConcludeMatch = path.match(/^\/v1\/legal-bulk-reviews\/([^/]+)\/conclude$/);
    if (method === "POST" && bulkConcludeMatch) {
      const setId = decodeURIComponent(bulkConcludeMatch[1]);
      const body = parseBody(init);
      const found = state.bulkReviews.find((b) => b.id === setId);
      if (!found) return jsonResponse({ message: "Bulk review set not found" }, 404);
      if (found.is_sampled || !found.conclusion_allowed) {
        return jsonResponse(
          {
            message:
              "Set-level conclusion is blocked until 100% of documents are read on an unsampled set.",
          },
          409,
        );
      }
      found.set_conclusion = String(body.conclusion ?? "");
      found.status = "completed";
      found.revision += 1;
      return jsonResponse(structuredClone(found));
    }

    const bulkGetMatch = path.match(/^\/v1\/legal-bulk-reviews\/([^/]+)$/);
    if (method === "GET" && bulkGetMatch) {
      const setId = decodeURIComponent(bulkGetMatch[1]);
      const found = state.bulkReviews.find((b) => b.id === setId);
      return found
        ? jsonResponse(structuredClone(found))
        : jsonResponse({ message: "Bulk review set not found" }, 404);
    }

    // -----------------------------------------------------------------------
    // M9 Governed Open-Web Research (/v1/legal-web-research*)
    // -----------------------------------------------------------------------
    if (method === "POST" && path === "/v1/legal-web-research/execute") {
      const body = parseBody(init);
      const workOrderId = String(body.work_order_id ?? "wo-preview-1");
      const rawQuery = String(body.query ?? "").trim();
      const privateTerms = Array.isArray(body.private_terms)
        ? (body.private_terms as string[])
        : [];
      let minimized = rawQuery;
      const redactions: string[] = [];
      for (const term of privateTerms) {
        if (term && minimized.toLowerCase().includes(term.toLowerCase())) {
          minimized = minimized.replace(new RegExp(term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi"), "[redacted]");
          redactions.push("private_term");
        }
      }
      const jurisdictions = Array.isArray(body.jurisdictions) && body.jurisdictions.length > 0
        ? (body.jurisdictions as string[])
        : ["UK"];
      const nowIso = new Date().toISOString();
      const created: WebResearchFinding = {
        id: `wf-preview-${++state.seq}`,
        revision: 1,
        owner_principal_id: "f1",
        matter_id: "m-1",
        work_order_id: workOrderId,
        minimized_query: minimized,
        redactions,
        jurisdiction: jurisdictions[0] ?? "UK",
        title: `Open-Web Pointer for "${minimized.slice(0, 60)}" (Preview)`,
        snippet:
          "Preview open-web research snippet. Untrusted web finding — requires professional verification; never official legal authority.",
        url: "https://www.legislation.gov.uk/ukpga/2004/34/section/214",
        url_source: "search_adapter",
        source_api: body.include_web_grounding ? "google_search_grounding" : "legislation.gov.uk",
        retrieved_at: nowIso,
        content_sha256: HASH_C,
        rights_note: "public_web_unverified_rights",
        provenance_class: "untrusted_web_finding",
        is_official_authority: false,
        corpus_identifier: null,
        requires_exact_human_review: true,
        verified_by_professional_id: null,
        verified_at: null,
        verification_notes: null,
      };
      state.webFindings.unshift(created);
      return jsonResponse(
        {
          work_order_id: workOrderId,
          minimized_query: minimized,
          redactions,
          adapter_statuses: { [jurisdictions[0] ?? "UK"]: "ok" },
          findings: [structuredClone(created)],
        },
        201,
      );
    }

    if (method === "GET" && path === "/v1/legal-web-research/findings") {
      const woId = url.searchParams.get("work_order_id");
      const list = woId
        ? state.webFindings.filter((f) => f.work_order_id === woId)
        : state.webFindings;
      return jsonResponse(structuredClone(list));
    }

    const webVerifyMatch = path.match(/^\/v1\/legal-web-research\/findings\/([^/]+)\/verify$/);
    if (method === "POST" && webVerifyMatch) {
      const findingId = decodeURIComponent(webVerifyMatch[1]);
      const body = parseBody(init);
      const found = state.webFindings.find((f) => f.id === findingId);
      if (!found) return jsonResponse({ message: "Web research finding not found" }, 404);
      found.verified_by_professional_id = "usr_lawyer_preview";
      found.verified_at = new Date().toISOString();
      found.verification_notes = String(body.verification_notes ?? "");
      found.revision += 1;
      return jsonResponse(structuredClone(found));
    }

    const webGetMatch = path.match(/^\/v1\/legal-web-research\/findings\/([^/]+)$/);
    if (method === "GET" && webGetMatch) {
      const findingId = decodeURIComponent(webGetMatch[1]);
      const found = state.webFindings.find((f) => f.id === findingId);
      return found
        ? jsonResponse(structuredClone(found))
        : jsonResponse({ message: "Web research finding not found" }, 404);
    }

    // -----------------------------------------------------------------------
    // M10 Negotiations (/v1/negotiations*)
    // -----------------------------------------------------------------------
    if (method === "POST" && path === "/v1/negotiations/authorities") {
      const body = parseBody(init);
      const id = `neg-auth-preview-${++state.seq}`;
      const created: NegotiationAuthority = {
        id,
        revision: 1,
        owner_principal_id: "f1",
        profile_id: String(body.profile_id ?? "p1"),
        professional_agent_id: "r1",
        matter_id: String(body.matter_id ?? "m-1"),
        client_user_id: "usr_client_preview",
        engagement_reference: String(body.engagement_reference ?? "ENG-PREVIEW"),
        counterparty_name: String(body.counterparty_name ?? "Counterparty"),
        approved_channel: (body.approved_channel as string | null) ?? null,
        objectives: Array.isArray(body.objectives) ? (body.objectives as string[]) : [],
        limits: (body.limits as Record<string, unknown>) ?? {},
        allowed_concessions: Array.isArray(body.allowed_concessions)
          ? (body.allowed_concessions as string[])
          : [],
        excluded_terms: Array.isArray(body.excluded_terms) ? (body.excluded_terms as string[]) : [],
        expires_at: String(body.expires_at ?? "2026-12-31T17:00:00Z"),
        authority_hash: HASH_B,
        client_approved_hash: null,
        client_approved_at: null,
        status: "draft",
        revoked_at: null,
      };
      state.negotiationAuthorities.unshift(created);
      return jsonResponse(structuredClone(created), 201);
    }

    const negAuthActionMatch = path.match(
      /^\/v1\/negotiations\/authorities\/([^/]+)\/(client-approve|revoke|positions)$/,
    );
    if (method === "POST" && negAuthActionMatch) {
      const authId = decodeURIComponent(negAuthActionMatch[1]);
      const action = negAuthActionMatch[2];
      const body = parseBody(init);
      const auth = state.negotiationAuthorities.find((a) => a.id === authId);
      if (!auth) return jsonResponse({ message: "Negotiation authority not found" }, 404);
      const nowIso = new Date().toISOString();

      if (action === "client-approve") {
        if (body.expected_authority_hash !== auth.authority_hash) {
          return jsonResponse({ message: "Authority hash mismatch." }, 409);
        }
        auth.client_approved_hash = auth.authority_hash;
        auth.client_approved_at = nowIso;
        auth.status = "active";
        auth.revision += 1;
        return jsonResponse(structuredClone(auth));
      }
      if (action === "revoke") {
        auth.status = "revoked";
        auth.revoked_at = nowIso;
        auth.revision += 1;
        return jsonResponse(structuredClone(auth));
      }
      if (action === "positions") {
        const isBinding = Boolean(body.is_binding_or_settlement);
        const created: NegotiationPosition = {
          id: `neg-pos-preview-${++state.seq}`,
          revision: 1,
          negotiation_authority_id: auth.id,
          owner_principal_id: "f1",
          matter_id: auth.matter_id,
          work_order_id: (body.work_order_id as string | null) ?? null,
          position_kind: String(body.position_kind ?? "counter_proposal"),
          summary: String(body.summary ?? ""),
          terms_body: (body.terms_body as Record<string, unknown>) ?? {},
          terms_hash: HASH_C,
          action_mode: isBinding ? "human_required" : (String(body.action_mode ?? "human_required") as "human_required" | "automatic"),
          is_binding_or_settlement: isBinding,
          client_exact_approval_hash: null,
          client_approved_by_user_id: null,
          client_approved_at: null,
          professional_exact_approval_id: null,
          professional_approved_hash: null,
          professional_approved_at: null,
          channel: (body.channel as string | null) ?? auth.approved_channel,
          channel_approved: Boolean(
            ((body.channel as string | null) ?? auth.approved_channel) &&
              auth.approved_channel &&
              ((body.channel as string | null) ?? auth.approved_channel) === auth.approved_channel,
          ),
          external_contact_blocked: true,
          drafted_by_agent_type: String(body.drafted_by_agent_type ?? "legal"),
          dispatched_by_actor_type: null,
          dispatched_by_user_id: null,
          dispatched_at: null,
          outbox_receipt_reference: null,
          client_visible_receipt: true,
          status: "awaiting_approvals",
        };
        state.negotiationPositions.unshift(created);
        return jsonResponse(structuredClone(created), 201);
      }
    }

    const negAuthGetMatch = path.match(/^\/v1\/negotiations\/authorities\/([^/]+)$/);
    if (method === "GET" && negAuthGetMatch) {
      const authId = decodeURIComponent(negAuthGetMatch[1]);
      const found = state.negotiationAuthorities.find((a) => a.id === authId);
      return found
        ? jsonResponse(structuredClone(found))
        : jsonResponse({ message: "Negotiation authority not found" }, 404);
    }

    const negPosActionMatch = path.match(
      /^\/v1\/negotiations\/positions\/([^/]+)\/(client-approve|professional-approve|dispatch)$/,
    );
    if (method === "POST" && negPosActionMatch) {
      const posId = decodeURIComponent(negPosActionMatch[1]);
      const action = negPosActionMatch[2];
      const body = parseBody(init);
      const pos = state.negotiationPositions.find((p) => p.id === posId);
      if (!pos) return jsonResponse({ message: "Negotiation position not found" }, 404);
      const nowIso = new Date().toISOString();

      if (action === "client-approve") {
        if (body.expected_terms_hash !== pos.terms_hash) {
          return jsonResponse({ message: "Terms hash mismatch." }, 409);
        }
        pos.client_exact_approval_hash = pos.terms_hash;
        pos.client_approved_by_user_id = "usr_client_preview";
        pos.client_approved_at = nowIso;
        pos.revision += 1;
        if (pos.professional_approved_hash === pos.terms_hash && pos.channel_approved) {
          pos.status = "approved";
        }
        return jsonResponse(structuredClone(pos));
      }
      if (action === "professional-approve") {
        if (body.expected_terms_hash !== pos.terms_hash) {
          return jsonResponse({ message: "Terms hash mismatch." }, 409);
        }
        pos.professional_exact_approval_id = "usr_lawyer_preview";
        pos.professional_approved_hash = pos.terms_hash;
        pos.professional_approved_at = nowIso;
        if (typeof body.approved_channel === "string" && body.approved_channel.trim()) {
          pos.channel = body.approved_channel.trim();
          pos.channel_approved = true;
        }
        pos.revision += 1;
        if (!pos.is_binding_or_settlement || pos.client_exact_approval_hash === pos.terms_hash) {
          if (pos.channel_approved) pos.status = "approved";
        }
        return jsonResponse(structuredClone(pos));
      }
      if (action === "dispatch") {
        if (body.actor_type === "legal_agent") {
          return jsonResponse(
            { message: "Legal agents never communicate directly with counterparties." },
            403,
          );
        }
        if (
          pos.is_binding_or_settlement &&
          (pos.client_exact_approval_hash !== pos.terms_hash ||
            pos.professional_approved_hash !== pos.terms_hash)
        ) {
          return jsonResponse(
            { message: "Binding/settlement positions require dual client and professional exact approval." },
            403,
          );
        }
        pos.dispatched_by_actor_type = String(body.actor_type ?? "professional_human");
        pos.dispatched_by_user_id = "usr_lawyer_preview";
        pos.dispatched_at = nowIso;
        if (typeof body.channel === "string" && body.channel.trim()) {
          pos.channel = body.channel.trim();
        }
        pos.outbox_receipt_reference =
          (body.outbox_receipt_reference as string | null) ?? `OUTBOX-PREVIEW-${++state.seq}`;
        pos.status = "dispatched";
        pos.revision += 1;
        return jsonResponse(structuredClone(pos));
      }
    }

    const negPosGetMatch = path.match(/^\/v1\/negotiations\/positions\/([^/]+)$/);
    if (method === "GET" && negPosGetMatch) {
      const posId = decodeURIComponent(negPosGetMatch[1]);
      const found = state.negotiationPositions.find((p) => p.id === posId);
      return found
        ? jsonResponse(structuredClone(found))
        : jsonResponse({ message: "Negotiation position not found" }, 404);
    }

    // -----------------------------------------------------------------------
    // M10 Filings (/v1/filings*)
    // -----------------------------------------------------------------------
    if (method === "POST" && path === "/v1/filings/packages") {
      const body = parseBody(init);
      const id = `fp-preview-${++state.seq}`;
      const created: FilingPackage = {
        id,
        revision: 1,
        owner_principal_id: "f1",
        profile_id: String(body.profile_id ?? "p1"),
        professional_agent_id: "r1",
        matter_id: String(body.matter_id ?? "m-1"),
        client_user_id: "usr_client_preview",
        work_order_id: (body.work_order_id as string | null) ?? null,
        engagement_reference: String(body.engagement_reference ?? "ENG-PREVIEW"),
        forum: String(body.forum ?? "County Court"),
        jurisdiction: String(body.jurisdiction ?? "England & Wales"),
        title: String(body.title ?? "Preview Filing Package"),
        forms_and_bundles: Array.isArray(body.forms_and_bundles)
          ? (body.forms_and_bundles as Array<Record<string, unknown>>)
          : [],
        checklist: Array.isArray(body.checklist)
          ? (body.checklist as Array<Record<string, unknown>>)
          : [],
        package_hash: HASH_D,
        computed_deadline_at: (body.computed_deadline_at as string | null) ?? null,
        deadline_status: "unconfirmed_candidate",
        filing_fee_minor: Number(body.filing_fee_minor ?? 0),
        filing_fee_currency: String(body.filing_fee_currency ?? "USD").toUpperCase(),
        fee_authority_reference: (body.fee_authority_reference as string | null) ?? null,
        client_authorized_hash: null,
        client_authorized_at: null,
        professional_approved_hash: null,
        professional_approved_by_user_id: null,
        professional_approved_at: null,
        professional_confirmed_forum_deadline_fees: false,
        status: "draft",
        submissions: [],
      };
      state.filingPackages.unshift(created);
      return jsonResponse(structuredClone(created), 201);
    }

    const filingActionMatch = path.match(
      /^\/v1\/filings\/packages\/([^/]+)\/(client-authorize|professional-approve|submissions)$/,
    );
    if (method === "POST" && filingActionMatch) {
      const pkgId = decodeURIComponent(filingActionMatch[1]);
      const action = filingActionMatch[2];
      const body = parseBody(init);
      const pkg = state.filingPackages.find((p) => p.id === pkgId);
      if (!pkg) return jsonResponse({ message: "Filing package not found" }, 404);
      const nowIso = new Date().toISOString();

      if (action === "client-authorize") {
        if (body.expected_package_hash !== pkg.package_hash) {
          return jsonResponse({ message: "Package hash mismatch." }, 409);
        }
        pkg.client_authorized_hash = pkg.package_hash;
        pkg.client_authorized_at = nowIso;
        if (typeof body.fee_authority_reference === "string" && body.fee_authority_reference.trim()) {
          pkg.fee_authority_reference = body.fee_authority_reference.trim();
        }
        pkg.status =
          pkg.professional_approved_hash === pkg.package_hash &&
          pkg.professional_confirmed_forum_deadline_fees
            ? "ready_to_submit"
            : "client_authorized";
        pkg.revision += 1;
        return jsonResponse(structuredClone(pkg));
      }

      if (action === "professional-approve") {
        if (body.expected_package_hash !== pkg.package_hash) {
          return jsonResponse({ message: "Package hash mismatch." }, 409);
        }
        pkg.professional_approved_hash = pkg.package_hash;
        pkg.professional_approved_by_user_id = "usr_lawyer_preview";
        pkg.professional_approved_at = nowIso;
        if (body.confirm_forum_deadline_fees) {
          pkg.professional_confirmed_forum_deadline_fees = true;
          pkg.deadline_status = "confirmed";
        }
        if (typeof body.fee_authority_reference === "string" && body.fee_authority_reference.trim()) {
          pkg.fee_authority_reference = body.fee_authority_reference.trim();
        }
        if (
          pkg.client_authorized_hash === pkg.package_hash &&
          pkg.professional_confirmed_forum_deadline_fees
        ) {
          pkg.status = "ready_to_submit";
        }
        pkg.revision += 1;
        return jsonResponse(structuredClone(pkg));
      }

      if (action === "submissions") {
        if (body.action_mode && body.action_mode !== "human_required") {
          return jsonResponse(
            { message: "Filing submissions are always human_required — timeout never files." },
            403,
          );
        }
        if (body.caller_is_legal_agent) {
          return jsonResponse({ message: "Legal agents may never submit filings." }, 403);
        }
        const actionIdentity = String(body.action_identity ?? "");
        const existing = (pkg.submissions ?? []).find((s) => s.action_identity === actionIdentity);
        if (existing) {
          return jsonResponse({ ...structuredClone(existing), replayed: true }, 201);
        }
        if (
          pkg.client_authorized_hash !== pkg.package_hash ||
          pkg.professional_approved_hash !== pkg.package_hash ||
          !pkg.professional_confirmed_forum_deadline_fees
        ) {
          return jsonResponse(
            {
              message:
                "Filing submission requires exact client authorization, professional approval, and confirmation of forum, deadline, and fees.",
            },
            403,
          );
        }
        const subStatus = String(body.initial_status ?? "submitted") as
          | "submitted"
          | "uncertain"
          | "confirmed";
        const createdSub: FilingSubmission = {
          id: `fsub-preview-${++state.seq}`,
          revision: 1,
          filing_package_id: pkg.id,
          owner_principal_id: "f1",
          matter_id: pkg.matter_id,
          action_mode: "human_required",
          action_identity: actionIdentity,
          package_hash: pkg.package_hash,
          submission_channel: String(
            body.submission_channel ?? "manual_with_receipt",
          ) as FilingSubmissionChannel,
          submitted_by_user_id: "usr_lawyer_preview",
          receipt_reference: (body.receipt_reference as string | null) ?? null,
          status: subStatus,
          submitted_at: nowIso,
          reconciled_at: null,
          reconciliation_notes: null,
          replayed: false,
        };
        pkg.submissions = [createdSub, ...(pkg.submissions ?? [])];
        pkg.status = subStatus === "confirmed" ? "confirmed" : "submitted";
        pkg.revision += 1;
        return jsonResponse(structuredClone(createdSub), 201);
      }
    }

    const filingReconcileMatch = path.match(/^\/v1\/filings\/submissions\/([^/]+)\/reconcile$/);
    if (method === "POST" && filingReconcileMatch) {
      const subId = decodeURIComponent(filingReconcileMatch[1]);
      const body = parseBody(init);
      for (const pkg of state.filingPackages) {
        const sub = (pkg.submissions ?? []).find((s) => s.id === subId);
        if (sub) {
          sub.status = String(body.reconciled_status ?? "confirmed") as "confirmed" | "failed";
          if (typeof body.receipt_reference === "string" && body.receipt_reference.trim()) {
            sub.receipt_reference = body.receipt_reference.trim();
          }
          sub.reconciliation_notes = (body.reconciliation_notes as string | null) ?? null;
          sub.reconciled_at = new Date().toISOString();
          sub.revision += 1;
          pkg.status = sub.status === "confirmed" ? "confirmed" : "failed";
          pkg.revision += 1;
          return jsonResponse(structuredClone(sub));
        }
      }
      return jsonResponse({ message: "Filing submission not found" }, 404);
    }

    const filingGetMatch = path.match(/^\/v1\/filings\/packages\/([^/]+)$/);
    if (method === "GET" && filingGetMatch) {
      const pkgId = decodeURIComponent(filingGetMatch[1]);
      const found = state.filingPackages.find((p) => p.id === pkgId);
      return found
        ? jsonResponse(structuredClone(found))
        : jsonResponse({ message: "Filing package not found" }, 404);
    }

    return null;
  };
}

let originalFetch: typeof fetch | null = null;

export function installWave2PreviewRouter() {
  setTokenProvider(async () => "preview-only-token");
  if (typeof globalThis.fetch !== "function") return;
  if (!originalFetch) {
    originalFetch = globalThis.fetch.bind(globalThis);
  }
  const baseFetch = originalFetch;
  const handler = createWave2MockHandler();
  globalThis.fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const mocked = await handler(input, init);
    if (mocked) return mocked;
    return baseFetch(input, init);
  };
}
