// Dev-only preview mock fetch router for Wave 2 endpoints
// (grounded research, referrals, firm legal agents, and billing).
// Imported only by src/preview/fixtures.ts (preview.html) and never bundled into production.
import { setTokenProvider } from "../lib/api";
import type {
  BillingCapabilitiesSummary,
  BillingNotices,
  BillingSettings,
  InvoiceDocumentPayload,
  InvoiceView,
  QuoteView,
} from "../lib/billingApi";
import { formatMinorCurrency } from "../lib/billingApi";
import type {
  MessageBudgetPolicyVersion,
  MessageBudgetView,
  ModelBudgetPolicyVersion,
  ModelBudgetView,
} from "../lib/budgetsApi";
import type {
  ContractSetView,
  DelegationPolicyView,
  DocumentReadingsCandidates,
  HeldRequestItem,
  MatterMandateItem,
} from "../lib/documentsExtendedApi";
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
import type {
  AccountingRepairPreview,
  AccountingRepairRecord,
  AdviceAdmissionDecisionView,
  AdvisoryCategoryDetail,
  CapabilitySuspensionSummary,
  ModelAllocationInspection,
  ModelAllocationReconstructionRecord,
  ModelUsageDetail,
  ModelUsageObservation,
  ModelUsageResolutionRecord,
  OperatorCapabilitiesReport,
  OperatorProfileRecord,
  UsageDisputeDecision,
  UsageDisputeInspection,
  VerificationDecisionRecord,
} from "../lib/operatorApi";
import type { ReferralRecord } from "../lib/referralsApi";
import type {
  LegalAssessmentDetail,
  ResearchPlanView,
} from "../lib/sourcedResearchApi";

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

  const billingCapabilities: BillingCapabilitiesSummary = {
    capabilities: {
      "billing.quotes": "available",
      "billing.invoices": "available",
      "billing.manual_payments": "available",
      "billing.provider_payments": "disabled",
      "billing.agent_money_actions": "blocked",
    },
    live_charging_enabled: false,
    agent_money_actions_allowed: false,
    note: "Preview mode: Manual payment confirmation is available; automated provider charging is disabled and agents cannot move money.",
  };

  function makeBudgetBundle(scopeKey: string, isOrg: boolean) {
    const modelCeiling = isOrg
      ? { max_tokens: 5_000_000, max_cost_usd_nanos: 50_000_000_000, max_model_calls: 2_000 }
      : { max_tokens: 1_000_000, max_cost_usd_nanos: 15_000_000_000, max_model_calls: 500 };
    const modelMaxTokens = isOrg ? 2_500_000 : 500_000;
    const modelMaxCost = isOrg ? 25_000_000_000 : 7_500_000_000;
    const modelMaxCalls = isOrg ? 1_000 : 250;
    const initialModelPolicy: ModelBudgetPolicyVersion = {
      id: `mbp-${isOrg ? "org" : "user"}-1`,
      schema: "model_budget_policy.v1",
      scope_key: scopeKey,
      revision: 1,
      actor_user_id: "usr_9f2c71",
      client_operation_id: `op-init-model-${isOrg ? "org" : "user"}`,
      max_tokens: modelMaxTokens,
      max_cost_usd_nanos: modelMaxCost,
      max_model_calls: modelMaxCalls,
      daily_timezone: "UTC",
      grants_execution: false,
      created_at: "2026-11-18T09:00:00Z",
      policy_hash: HASH_A,
      authority_hash: HASH_B,
    };
    const modelView: ModelBudgetView = {
      scope_key: scopeKey,
      revision: 1,
      policy: initialModelPolicy,
      platform_ceiling: modelCeiling,
      today: {
        period_start: "2026-11-21",
        resets_at: "2026-11-22T00:00:00Z",
        max_tokens: modelMaxTokens,
        max_cost_usd_nanos: modelMaxCost,
        max_model_calls: modelMaxCalls,
        model_calls_admitted: isOrg ? 142 : 18,
        model_calls_available: modelMaxCalls - (isOrg ? 142 : 18),
        tokens_used: isOrg ? 412_000 : 64_500,
        tokens_reserved: isOrg ? 25_000 : 8_000,
        cost_accounted_usd_nanos: isOrg ? 3_420_000_000 : 480_000_000,
        cost_reserved_usd_nanos: isOrg ? 250_000_000 : 75_000_000,
        tokens_available: modelMaxTokens - (isOrg ? 437_000 : 72_500),
        cost_available_usd_nanos: modelMaxCost - (isOrg ? 3_670_000_000 : 555_000_000),
      },
      cost_basis: "Approved upper-rate ceiling (non-invoice)",
      model_call_basis: "Admitted worker model invocations (UTC day)",
      grants_execution: false,
    };

    const msgCeiling = isOrg ? 1_000 : 100;
    const msgMax = isOrg ? 500 : 50;
    const initialMsgPolicy: MessageBudgetPolicyVersion = {
      id: `msgbp-${isOrg ? "org" : "user"}-1`,
      schema: "message_budget_policy.v1",
      scope_key: scopeKey,
      revision: 1,
      actor_user_id: "usr_9f2c71",
      client_operation_id: `op-init-msg-${isOrg ? "org" : "user"}`,
      max_messages: msgMax,
      daily_timezone: "UTC",
      grants_execution: false,
      snapshot_hash: HASH_C,
      created_at: "2026-11-18T09:05:00Z",
    };
    const messageView: MessageBudgetView = {
      scope_key: scopeKey,
      revision: 1,
      policy: initialMsgPolicy,
      platform_ceiling: msgCeiling,
      today: {
        period_start: "2026-11-21",
        max_messages: msgMax,
        messages_admitted: isOrg ? 37 : 6,
        messages_available: msgMax - (isOrg ? 37 : 6),
      },
      enforcement_started_at: "2026-11-01T00:00:00Z",
      accounting_state: "current",
      coverage: "Outbound network agent messages (sender scope)",
      grants_execution: false,
    };

    return {
      model: modelView,
      modelVersions: [initialModelPolicy],
      message: messageView,
      messageVersions: [initialMsgPolicy],
    };
  }

  const personalBudget = makeBudgetBundle("user:00000000000000000000000000000001", false);
  const orgBudgets: Record<string, ReturnType<typeof makeBudgetBundle>> = {
    f1: makeBudgetBundle("organisation:000000000000000000000000000000f1", true),
  };

  const sourcedAssessments: LegalAssessmentDetail[] = [
    {
      id: "asr-preview-1",
      plan_id: "rp-preview-1",
      matter_id: "m-1",
      assessment_id: "as-preview-1",
      revision: 2,
      run_number: 1,
      outcome: "answer",
      state: "current",
      content_hash: HASH_A,
      released_at: "2026-11-20T14:00:00Z",
      last_checked_at: "2026-11-21T08:30:00Z",
      stale: null,
      reply: {
        type: "legal_assessment_reply",
        schema: "legal_assessment_reply.v1",
        outcome: "answer",
        plan_id: "rp-preview-1",
        assessment_id: "asr-preview-1",
        message:
          "Verified official-corpus statutory framework for England & Wales assured shorthold tenancy deposit protection.",
        is_legal_authority: true,
        attribution: "Official sourced corpus (verified snapshot)",
        assessed_on: "2026-11-20",
        evidence_checked_at: "2026-11-21T08:30:00Z",
        summary: {
          text: "Under Housing Act 2004 ss.213–214, a landlord receiving a tenancy deposit for an assured shorthold tenancy must protect it in an authorised scheme and give prescribed information within 30 days.",
          finding_ids: ["fnd-1"],
          status: "verified",
        },
        findings: [
          {
            id: "fnd-1",
            issue_id: "iss-1",
            claim_kind: "statutory_rule",
            statement:
              "A tenancy deposit paid in connection with an assured shorthold tenancy must be protected in an authorised scheme within 30 days of receipt.",
            conditions: ["Applies to assured shorthold tenancies in England & Wales"],
            assumptions: ["Deposit payment receipt date is confirmed by bank record"],
            legal_citations: [
              {
                anchor_id: "uk-ha2004-s213-3",
                source_id: "ukpga/2004/34",
                version_id: "2026-11-01",
                quote:
                  "Where a landlord receives a tenancy deposit in connection with a shorthold tenancy, the initial requirements of an authorised scheme must be complied with by the landlord in relation to the deposit within the period of 30 days beginning with the date on which it is received.",
                byte_start: 1024,
                byte_end: 1318,
                currentness: "verified_current",
                binds: "direct_rule",
                checked_at: "2026-11-21T08:30:00Z",
              },
            ],
            document_citations: [
              {
                anchor_id: "cl-4.5",
                locator: "Tenancy agreement.pdf · Clause 4.5",
                quote: "The landlord must protect the deposit within 30 days.",
              },
            ],
          },
        ],
        unanswered: [],
        questions: [],
        limits: [
          "Official corpus assessment covers statutory rules as of 2026-11-20 and does not verify individual bank transaction dates.",
        ],
      },
      assessment: {
        limits: [
          "Official corpus assessment covers statutory rules as of 2026-11-20 and does not verify individual bank transaction dates.",
        ],
      },
      bindings: { corpus_snapshot: "2026-11-01" },
      validation: {
        removed_finding_ids: [],
        violation_codes: [],
        release_decision: { decision: "released" },
      },
    },
    {
      id: "asr-preview-2",
      plan_id: "rp-preview-2",
      matter_id: "m-1",
      assessment_id: "as-preview-2",
      revision: 1,
      run_number: 1,
      outcome: "lawyer_review",
      state: "current",
      content_hash: HASH_B,
      released_at: null,
      last_checked_at: "2026-11-21T09:00:00Z",
      stale: null,
      reply: {
        type: "legal_assessment_reply",
        schema: "legal_assessment_reply.v1",
        outcome: "lawyer_review",
        plan_id: "rp-preview-2",
        assessment_id: "asr-preview-2",
        message:
          "Fact-specific penalty multiplier guidance is held for review by a qualified England & Wales housing lawyer.",
        is_legal_authority: false,
        findings: [],
        unanswered: [],
        questions: [],
        limits: ["Fact-specific strategic advice requires qualified lawyer sign-off."],
      },
      assessment: {
        limits: ["Fact-specific strategic advice requires qualified lawyer sign-off."],
      },
      bindings: { corpus_snapshot: "2026-11-01" },
      validation: {
        removed_finding_ids: [],
        violation_codes: [],
        release_decision: { decision: "held_for_lawyer_review" },
      },
    },
  ];

  const researchPlans: Record<string, ResearchPlanView> = {
    "rp-preview-1": {
      id: "rp-preview-1",
      matter_id: "m-1",
      state: "completed",
      stage: "validated",
      outcome: "answer",
      outcome_reason: null,
      pending_inputs: [],
      jurisdiction: "England & Wales",
      as_of: "2026-11-20",
      as_of_omitted: false,
      run_number: 1,
      wait_until: null,
      wait_code: null,
      budget: { max_tokens: 40000, max_queries: 6 },
      usage: { tokens_used: 8420, queries_used: 2 },
      deadline_at: null,
      gap_recheck: false,
      issues: [
        {
          id: "iss-1",
          state: "answered",
          completion_reason: "cited_official_text",
          queries_used: 2,
          reformulations_used: 0,
          rejected_phrasings: 0,
        },
      ],
      run: {
        request_id: "req-rp-1",
        task_id: "task-rp-1",
        job_id: "job-rp-1",
        job_state: "done",
      },
      assessment_id: "asr-preview-1",
      reply: sourcedAssessments[0].reply,
      dispatch_state: "done",
    },
  };

  interface PreviewHeldAssessment {
    review_id: string;
    state: string;
    matter_id: string;
    assessment_revision_id: string;
    assessment_revision: number;
    assessment_hash: string;
    exact_reply_text: string;
    exact_reply_hash: string;
    required_reviewer_scope: Record<string, unknown>;
    recipient_agent_id: string | null;
    assigned_reviewer_user_id: string | null;
    recheck_token: string;
    deadline_at: string | null;
    decided_by_user_id: string | null;
    decided_at: string | null;
    invalidation_reason: string | null;
    created_at: string;
    citations: Array<{
      finding_id: string;
      provider: string;
      anchor_id: string;
      source_id: string;
      version_id: string;
      quote: string;
      currentness: string;
      binds: string;
      snapshot_state: string;
      snapshot_content_hash: string;
    }>;
    live_recheck: {
      valid: boolean;
      reasons: string[];
      evidence_hash: string;
      reading_hash: string;
      assessment_hash: string;
    };
    validation?: { unverified_specifics?: Record<string, string[]> };
  }

  const heldAssessments: PreviewHeldAssessment[] = [
    {
      review_id: "har-preview-1",
      state: "pending",
      matter_id: "m-1",
      assessment_revision_id: "asr-preview-2",
      assessment_revision: 1,
      assessment_hash: HASH_B,
      exact_reply_text:
        "Based on Housing Act 2004 s.214(4), where a tenancy deposit was not protected within 30 days, the county court must order repayment and a statutory penalty between 1x and 3x the deposit amount. A supervising lawyer must review the correspondence timeline before advising on the likely penalty band.",
      exact_reply_hash: HASH_C,
      required_reviewer_scope: {
        jurisdictions: ["England & Wales"],
        practice_areas: ["Housing"],
      },
      recipient_agent_id: "r1",
      assigned_reviewer_user_id: "usr_9f2c71",
      recheck_token: HASH_D,
      deadline_at: "2026-12-05T17:00:00Z",
      decided_by_user_id: null,
      decided_at: null,
      invalidation_reason: null,
      created_at: "2026-11-21T09:05:00Z",
      // Preview fixture: a period the cited sources don't state.
      validation: { unverified_specifics: { "fnd-2": ["14 days"] } },
      citations: [
        {
          finding_id: "fnd-2",
          provider: "open_alvary_official",
          anchor_id: "uk-ha2004-s214-4",
          source_id: "ukpga/2004/34",
          version_id: "2026-11-01",
          quote:
            "The court must order the landlord to pay to the applicant a sum of money not less than the amount of the deposit and not more than three times the amount of the deposit.",
          currentness: "verified_current",
          binds: "direct_rule",
          snapshot_state: "active",
          snapshot_content_hash: HASH_A,
        },
      ],
      live_recheck: {
        valid: true,
        reasons: [],
        evidence_hash: HASH_A,
        reading_hash: HASH_B,
        assessment_hash: HASH_B,
      },
    },
  ];

  const heldRequestsByMatter: Record<string, HeldRequestItem[]> = {
    "m-1": [
      {
        id: "hr-preview-1",
        matter_id: "m-1",
        recipient_agent_id: "r2",
        recipient_name: "Northgate Tenant Law",
        purpose: "substantive_advice",
        state: "held",
        reason: "Awaiting conflict screening clearance and exact client consent.",
        revision: 1,
        created_at: "2026-11-20T15:10:00Z",
        expires_at: "2026-12-20T15:10:00Z",
      },
    ],
  };

  const mandatesByMatter: Record<string, MatterMandateItem[]> = {
    "m-1": [
      {
        id: "man-preview-1",
        matter_id: "m-1",
        goal: "Ask whether they handle unprotected deposit claims and consultation terms",
        state: "active",
        allowed_recipient_agent_ids: ["r1"],
        allowed_message_types: ["service_query"],
        shareable_fact_keys: ["jurisdiction", "tenancy_type", "deposit_amount"],
        max_messages: 3,
        created_at: "2026-11-18T11:00:00Z",
        expires_at: "2026-12-18T11:00:00Z",
      },
    ],
  };

  const readingsByDoc: Record<string, DocumentReadingsCandidates> = {
    d1: {
      document_id: "d1",
      document_version_id: "v1",
      ready_for_selection: true,
      blocked_reason: null,
      views: [
        {
          view: "clean_text",
          available: true,
          reason: null,
          requires_revision_selection: false,
          selectable_revision_ids: [],
        },
      ],
      revisions: [],
      extraction_version_id: "ext-v1",
      document_sha256: HASH_A,
      extraction_hash: HASH_B,
      revision_map_hash: HASH_C,
      detected_features: ["clauses", "page_numbers"],
      omitted_features: [],
      unsupported_features: [],
      warnings: [],
      readings: [
        {
          id: "rd-preview-1",
          document_id: "d1",
          document_version_id: "v1",
          extraction_version_id: "ext-v1",
          view: "clean_text",
          state: "confirmed",
          state_reason: null,
          revision: 1,
          document_sha256: HASH_A,
          extraction_hash: HASH_B,
          revision_map_hash: HASH_C,
          reading_hash: HASH_D,
          selected_revision_ids: [],
          detected_features: ["clauses"],
          omitted_features: [],
          unsupported_features: [],
          revision_metadata: [],
          alternative_anchor_ids: [],
          confirmed: true,
          confirmed_by_user_id: "usr_client_preview",
          confirmed_at: "2026-11-18T10:00:00Z",
          supersedes_id: null,
        },
      ],
      default_view: "clean_text",
    },
  };

  const contractSetsByMatter: Record<string, ContractSetView[]> = {
    "m-1": [
      {
        id: "cs-preview-1",
        matter_id: "m-1",
        state: "confirmed",
        state_reason: null,
        revision: 1,
        set_hash: HASH_C,
        members: [
          {
            reading_version_id: "rd-preview-1",
            role: "main",
            label: "Tenancy agreement.pdf",
            reading_hash: HASH_D,
          },
        ],
        assertions: [],
        gaps: [],
        unresolved_conflicts: [],
        confirmed: true,
        confirmed_by_user_id: "usr_client_preview",
        confirmed_at: "2026-11-18T10:15:00Z",
        supersedes_id: null,
        ready_for_advice: true,
        contract_set_ref: { id: "cs-preview-1", hash: HASH_C },
      },
    ],
  };

  const delegationPolicies: Record<string, DelegationPolicyView> = {
    c3: {
      policy_id: "dp-preview-1",
      workflow_version_id: "wf-v3",
      config_id: "c3",
      version: 3,
      selected: true,
      configuration_matches: true,
      policy_hash: HASH_A,
      workflow_hash: HASH_B,
      created_by_user_id: "usr_9f2c71",
      owner_principal: "f1",
      agent_id: "r1",
      status: "published",
      runtime_enforced: true,
      runtime_hold_reason: null,
      policy: {
        default_mode: "human_review",
        auto_reply_scopes: ["service_information"],
        escalation_keywords: ["eviction", "injunction", "court date"],
      },
      workflow: { steps: ["intake", "conflict_gate", "review_or_reply"] },
      pending: [],
      unverified_rule_ids: [],
    },
  };

  const operatorCapabilities: OperatorCapabilitiesReport = {
    environment: "preview",
    gcp_region: "europe-west2",
    capabilities: {
      "auth.firebase": {
        state: "configured",
        live_access: "not_verified",
        mode: "jwks",
        detail: "Preview mock: Firebase Auth RS256 verification configured (not live-verified).",
      },
      models: {
        provider: "vertex_ai",
        primary: {
          state: "configured",
          provider: "vertex_ai",
          model_id: "gemini-2.5-pro",
          region: "europe-west2",
          live_access: "not_verified",
        },
        bulk: {
          state: "configured",
          provider: "vertex_ai",
          model_id: "gemini-2.5-flash",
          region: "europe-west2",
          live_access: "not_verified",
        },
        fallback: {
          state: "configured",
          provider: "vertex_ai",
          model_id: "gemini-2.5-flash-lite",
          region: "europe-west2",
          live_access: "not_verified",
        },
        task_budget: {
          state: "configured",
          missing_rate_roles: [],
          counting: "Pre-call token ceiling reservation + post-call settlement",
          cost_accounting: "Approved upper-rate USD nanos (not an invoice)",
          live_access: "not_verified",
        },
        detail: "Preview configuration snapshot — live provider reachability is not probed here.",
      },
      "worker.dispatch": {
        state: "configured",
        mode: "cloud_tasks",
        live_access: "not_verified",
        detail: "Durable task dispatch configured.",
      },
      "worker.oidc": {
        state: "configured",
        live_access: "not_verified",
        detail: "OIDC audience bound for worker endpoints.",
      },
      database: {
        state: "available",
        live_access: "not_verified",
        detail: "PostgreSQL pool configured.",
      },
      "professional.substantive_responses": {
        state: "gated",
        detail: "Requires cleared conflict screening and exact client disclosure consent.",
        allowed_reply_scopes: ["service_information", "scheduling"],
        gated_reply_scopes: ["legal_advice", "case_assessment"],
      },
      documents: {
        state: "configured",
        live_access: "not_verified",
        detail: "Private document store + malware scan + extraction pipeline.",
      },
      "notifications.in_app": {
        state: "available",
        live_access: "not_verified",
        detail: "Content-free in-app notification feed enabled.",
      },
      "notifications.email": {
        state: "not_configured",
        detail: "Email delivery adapter not configured in preview.",
      },
      consultations: {
        state: "available",
        live_access: "not_verified",
        calendar_booking: "deferred",
        email_notices: "not_configured",
        detail: "Structured consultation requests available; calendar sync deferred.",
      },
    },
    limits: {
      step_budget_seconds: 120,
      worker_request_timeout_seconds: 180,
      lease_seconds: 90,
      dispatch_deadline_seconds: 300,
      model_daily: {
        period: "utc_day",
        platform: {
          max_tokens: 50_000_000,
          max_model_calls: 25_000,
          max_cost_usd_nanos: 250_000_000_000,
        },
        user: {
          max_tokens: 1_000_000,
          max_model_calls: 500,
          max_cost_usd_nanos: 15_000_000_000,
        },
        organisation: {
          max_tokens: 5_000_000,
          max_model_calls: 2_000,
          max_cost_usd_nanos: 50_000_000_000,
        },
      },
      message_daily: {
        period: "utc_day",
        platform: 10_000,
        user: 100,
        organisation: 1_000,
      },
    },
    note: "Preview capability report reflects configured process state only; configured does not guarantee live third-party availability.",
  };

  const advisoryCategories: AdvisoryCategoryDetail[] = [
    {
      id: "ac-preview-1",
      category_key: "ew_housing_deposit_info_v1",
      version: 1,
      state: "approved_for_pilot",
      revision: 2,
      content_hash: HASH_A,
      created_by_user_id: "usr_operator_1",
      state_reason: "Pilot entry approved with verified statutory corpus coverage.",
      title: "England & Wales Tenancy Deposit Statutory Orientation (Preview)",
      scope: {
        jurisdictions: ["England & Wales"],
        topic_families: ["housing", "landlord_and_tenant"],
        issue_families: ["deposit_protection"],
        party_roles: ["tenant"],
      },
      required_facts: ["jurisdiction", "tenancy_type", "deposit_amount"],
      required_source_classes: ["open_alvary_official"],
      source_checks: {
        currentness_required: true,
        applicability_required: true,
      },
      permitted_claim_kinds: ["statutory_rule", "procedural_step"],
      permitted_recommendation_types: ["scheme_lookup", "document_preparation"],
      prohibited_outputs: ["binding_settlement_advice", "litigation_outcome_guarantee"],
      review_triggers: ["court_date", "eviction_notice", "penalty_multiplier_estimate"],
      evaluation_evidence: { passed: 24, total: 24 },
      evaluation_evidence_hash: HASH_B,
      contract_family: "residential_tenancy",
      supported_languages: ["en"],
      qualified_approvers: [{ user_id: "usr_9f2c71", scope: { jurisdictions: ["England & Wales"] } }],
      generator_version: "gen-1.2.0",
      validator_version: "val-1.2.0",
      prompt_version: "prm-1.1.0",
      producing_pipeline_hash: HASH_C,
      effective_at: "2026-11-15T00:00:00Z",
      expires_at: "2027-05-15T00:00:00Z",
      activation_blockers: ["Needs 2nd qualified activation sign-off"],
      activated_at: null,
      suspended_at: null,
      approvals: [
        {
          id: "apr-1",
          kind: "pilot_entry",
          approver_user_id: "usr_9f2c71",
          current: true,
          content_hash: HASH_A,
          evaluation_evidence_hash: HASH_B,
          verified_scope: { jurisdictions: ["England & Wales"] },
          statement: "Verified against Housing Act 2004 official corpus snapshots.",
          evidence_refs: ["eval-ew-housing-2026-11"],
          recorded_at: "2026-11-15T10:00:00Z",
        },
      ],
      transition_receipts: [
        {
          id: "rcpt-1",
          category_version_id: "ac-preview-1",
          category_key: "ew_housing_deposit_info_v1",
          category_version: 1,
          prior_state: "draft",
          resulting_state: "approved_for_pilot",
          operator_user_id: "usr_operator_1",
          roadmap_approval_record_ids: ["rm-2026-11-01"],
          qualified_approvers: [{ user_id: "usr_9f2c71" }],
          category_hash: HASH_A,
          evaluation_hash: HASH_B,
          producing_pipeline_hash: HASH_C,
          reason: "Pilot criteria met.",
          receipt_hash: HASH_D,
          created_at: "2026-11-15T10:05:00Z",
        },
      ],
    },
  ];

  const modelUsageDetails: Record<string, ModelUsageDetail> = {
    "call-preview-1": {
      id: "call-preview-1",
      task_id: "task-preview-91",
      job_id: "job-preview-91",
      lease_token: 4,
      model: "gemini-2.5-pro",
      location: "europe-west2",
      state: "uncertain",
      created_at: "2026-11-21T07:45:00Z",
      updated_at: "2026-11-21T07:46:10Z",
      count_source: "vertex_count_tokens",
      counted_input_tokens: 4_200,
      max_output_tokens: 2_048,
      reserved_tokens: 6_248,
      reserved_cost_usd_nanos: 45_000_000,
      actual_input_tokens: null,
      actual_output_tokens: null,
      accounted_tokens: null,
      accounted_cost_usd_nanos: null,
      usage_source: null,
      error_code: "upstream_timeout",
      input_rate_usd_nanos: 1_250,
      output_rate_usd_nanos: 10_000,
      rate_source: "vertex_rate_card_2026_11",
      rate_expires_at: "2026-12-31T00:00:00Z",
      allowance_status: "reserved",
      allowance_scope_hash: HASH_A,
      snapshot: HASH_D,
      worker: {
        state: "released",
        lease_token: 4,
        lease_expires_at: null,
      },
      resolution: null,
    },
  };

  const modelUsageObservations: Record<string, ModelUsageObservation[]> = {
    "call-preview-1": [
      {
        id: "obs-preview-1",
        call_id: "call-preview-1",
        created_at: "2026-11-21T07:46:05Z",
        observation_hash: HASH_B,
        input_tokens: 4_200,
        output_tokens: 0,
        usage_source: "worker_timeout_probe",
        tokens_added: 0,
        cost_added_usd_nanos: 0,
      },
    ],
  };

  const accountingRepairs: Record<string, AccountingRepairRecord[]> = {};
  const usageDisputeHistory: Record<string, UsageDisputeDecision[]> = {};

  return {
    catalog,
    referrals,
    legalAgents,
    workOrders,
    workProducts,
    billingSettingsByAgent,
    billingCapabilities,
    quotes,
    invoices,
    workPlans,
    bulkReviews,
    webFindings,
    negotiationAuthorities,
    negotiationPositions,
    filingPackages,
    personalBudget,
    orgBudgets,
    sourcedAssessments,
    researchPlans,
    heldAssessments,
    heldRequestsByMatter,
    mandatesByMatter,
    readingsByDoc,
    documentQuestionsByMatter: {} as Record<string, Array<Record<string, unknown>>>,
    contractSetsByMatter,
    delegationPolicies,
    operatorCapabilities,
    advisoryCategories,
    modelUsageDetails,
    modelUsageObservations,
    accountingRepairs,
    usageDisputeHistory,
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

    // Declared before the "/v1/referrals/{id}" matcher, as in the API.
    if (method === "GET" && path === "/v1/referrals/referable-matters") {
      const hoursAgo = (h: number) => new Date(Date.now() - h * 3_600_000).toISOString();
      return jsonResponse({
        matters: [
          {
            matter_id: "8c2f61d0a94e4b7f9e13c5a2d6b80f41",
            sources: ["consultation"],
            last_activity_at: hoursAgo(5),
            jurisdiction: "England & Wales",
            topic: "tenancy_deposit",
            shared_fact_keys: ["deposit_amount", "jurisdiction", "tenancy_type"],
          },
          {
            matter_id: "3b9e07c4f1d24a6c8b5e2f9d0a7c1e63",
            sources: ["conversation"],
            last_activity_at: hoursAgo(52),
            jurisdiction: null,
            topic: null,
            shared_fact_keys: ["jurisdiction"],
          },
        ],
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

    // -----------------------------------------------------------------------
    // Wave 4: Billing Capabilities & Work Order Completion
    // -----------------------------------------------------------------------
    if (method === "GET" && path === "/v1/billing/capabilities") {
      return jsonResponse(structuredClone(state.billingCapabilities));
    }

    const workOrderCompleteMatch = path.match(/^\/v1\/legal-work-orders\/([^/]+)\/complete$/);
    if (method === "POST" && workOrderCompleteMatch) {
      const orderId = decodeURIComponent(workOrderCompleteMatch[1]);
      const order = state.workOrders.find((o) => o.id === orderId);
      if (!order) return jsonResponse({ message: "Work order not found" }, 404);
      order.state = "delivered";
      order.completed_at = new Date().toISOString();
      order.revision += 1;
      return jsonResponse(structuredClone(order));
    }

    // -----------------------------------------------------------------------
    // Wave 4: Usage Budgets (/v1/model-budget*, /v1/message-budget*,
    // /v1/organisations/*/model-budget*, /v1/organisations/*/message-budget*)
    // -----------------------------------------------------------------------
    const resolveBudgetBundle = (orgId?: string) => {
      if (!orgId) return state.personalBudget;
      if (!state.orgBudgets[orgId]) {
        const cloned = structuredClone(state.orgBudgets.f1);
        const scopeKey = `organisation:${orgId}`;
        cloned.model.scope_key = scopeKey;
        cloned.message.scope_key = scopeKey;
        state.orgBudgets[orgId] = cloned;
      }
      return state.orgBudgets[orgId];
    };

    const budgetMatch = path.match(
      /^(?:\/v1\/organisations\/([^/]+))?\/v1\/(model-budget|message-budget)(\/versions)?$|^\/v1\/(?:organisations\/([^/]+)\/)?(model-budget|message-budget)(\/versions)?$/,
    );
    if (budgetMatch) {
      const orgId = budgetMatch[1]
        ? decodeURIComponent(budgetMatch[1])
        : budgetMatch[4]
          ? decodeURIComponent(budgetMatch[4])
          : undefined;
      const kind = (budgetMatch[2] || budgetMatch[5]) as "model-budget" | "message-budget";
      const isVersions = Boolean(budgetMatch[3] || budgetMatch[6]);
      const bundle = resolveBudgetBundle(orgId);

      if (kind === "model-budget") {
        if (method === "GET" && isVersions) {
          return jsonResponse({
            versions: structuredClone(bundle.modelVersions),
            next_after_revision: null,
          });
        }
        if (method === "GET") {
          return jsonResponse(structuredClone(bundle.model));
        }
        if (method === "PUT") {
          const body = parseBody(init);
          const expectedRev = Number(body.expected_revision ?? -1);
          if (expectedRev !== bundle.model.revision) {
            return jsonResponse(
              { message: `Budget revision conflict (expected ${bundle.model.revision}).` },
              409,
            );
          }
          const maxTokens = Number(body.max_tokens ?? bundle.model.today.max_tokens);
          const maxCost = Number(body.max_cost_usd_nanos ?? bundle.model.today.max_cost_usd_nanos);
          const maxCalls =
            body.max_model_calls !== undefined && body.max_model_calls !== null
              ? Number(body.max_model_calls)
              : bundle.model.today.max_model_calls;
          const nextRev = bundle.model.revision + 1;
          const savedPolicy: ModelBudgetPolicyVersion = {
            id: `mbp-${++state.seq}`,
            schema: "model_budget_policy.v1",
            scope_key: bundle.model.scope_key,
            revision: nextRev,
            actor_user_id: "usr_9f2c71",
            client_operation_id: String(body.client_operation_id ?? `op-${state.seq}`),
            max_tokens: maxTokens,
            max_cost_usd_nanos: maxCost,
            max_model_calls: maxCalls,
            daily_timezone: "UTC",
            grants_execution: false,
            created_at: new Date().toISOString(),
            policy_hash: HASH_B,
            authority_hash: HASH_C,
          };
          bundle.model.revision = nextRev;
          bundle.model.policy = savedPolicy;
          bundle.model.today.max_tokens = maxTokens;
          bundle.model.today.max_cost_usd_nanos = maxCost;
          bundle.model.today.max_model_calls = maxCalls;
          bundle.model.today.tokens_available = Math.max(
            0,
            maxTokens - bundle.model.today.tokens_used - bundle.model.today.tokens_reserved,
          );
          bundle.model.today.cost_available_usd_nanos = Math.max(
            0,
            maxCost -
              bundle.model.today.cost_accounted_usd_nanos -
              bundle.model.today.cost_reserved_usd_nanos,
          );
          bundle.model.today.model_calls_available = Math.max(
            0,
            maxCalls - bundle.model.today.model_calls_admitted,
          );
          bundle.modelVersions.unshift(savedPolicy);
          return jsonResponse({
            saved_policy: structuredClone(savedPolicy),
            current: structuredClone(bundle.model),
          });
        }
      }

      if (kind === "message-budget") {
        if (method === "GET" && isVersions) {
          return jsonResponse({
            versions: structuredClone(bundle.messageVersions),
            next_after_revision: null,
          });
        }
        if (method === "GET") {
          return jsonResponse(structuredClone(bundle.message));
        }
        if (method === "PUT") {
          const body = parseBody(init);
          const expectedRev = Number(body.expected_revision ?? -1);
          if (expectedRev !== bundle.message.revision) {
            return jsonResponse(
              { message: `Message budget revision conflict (expected ${bundle.message.revision}).` },
              409,
            );
          }
          const maxMessages = Number(body.max_messages ?? bundle.message.today.max_messages);
          const nextRev = bundle.message.revision + 1;
          const savedPolicy: MessageBudgetPolicyVersion = {
            id: `msgbp-${++state.seq}`,
            schema: "message_budget_policy.v1",
            scope_key: bundle.message.scope_key,
            revision: nextRev,
            actor_user_id: "usr_9f2c71",
            client_operation_id: String(body.client_operation_id ?? `op-${state.seq}`),
            max_messages: maxMessages,
            daily_timezone: "UTC",
            grants_execution: false,
            snapshot_hash: HASH_D,
            created_at: new Date().toISOString(),
          };
          bundle.message.revision = nextRev;
          bundle.message.policy = savedPolicy;
          bundle.message.today.max_messages = maxMessages;
          bundle.message.today.messages_available = Math.max(
            0,
            maxMessages - bundle.message.today.messages_admitted,
          );
          bundle.messageVersions.unshift(savedPolicy);
          return jsonResponse({
            saved_policy: structuredClone(savedPolicy),
            current: structuredClone(bundle.message),
          });
        }
      }
    }

    // -----------------------------------------------------------------------
    // Wave 4: Sourced Official-Corpus Research & Assessments
    // -----------------------------------------------------------------------
    const sourcedStartMatch = path.match(/^\/v1\/matters\/([^/]+)\/research$/);
    if (method === "POST" && sourcedStartMatch) {
      const matterId = decodeURIComponent(sourcedStartMatch[1]);
      const body = parseBody(init);
      const planId = `rp-preview-${++state.seq}`;
      const baseAssessment = state.sourcedAssessments[0];
      const createdPlan: ResearchPlanView = {
        ...structuredClone(state.researchPlans["rp-preview-1"]),
        id: planId,
        matter_id: matterId,
        as_of: (body.as_of as string | null) ?? "2026-11-21",
        as_of_omitted: Boolean(body.as_of_omitted),
        assessment_id: baseAssessment.id,
        created: true,
        reply: {
          ...structuredClone(baseAssessment.reply!),
          plan_id: planId,
          message: `Official-corpus assessment completed for: ${String(body.question ?? "matter question").slice(0, 140)}`,
        },
      };
      state.researchPlans[planId] = createdPlan;
      return jsonResponse(structuredClone(createdPlan), 201);
    }

    const sourcedPlanMatch = path.match(
      /^\/v1\/matters\/([^/]+)\/research\/([^/]+)(?:\/(recheck))?$/,
    );
    if (sourcedPlanMatch) {
      const planId = decodeURIComponent(sourcedPlanMatch[2]);
      const action = sourcedPlanMatch[3];
      const existing = state.researchPlans[planId] ?? state.researchPlans["rp-preview-1"];
      if (method === "POST" && action === "recheck") {
        existing.run_number += 1;
        return jsonResponse(structuredClone(existing));
      }
      if (method === "GET" && !action) {
        return jsonResponse(structuredClone(existing));
      }
    }

    const assessmentsListMatch = path.match(/^\/v1\/matters\/([^/]+)\/assessments$/);
    if (method === "GET" && assessmentsListMatch) {
      const matterId = decodeURIComponent(assessmentsListMatch[1]);
      const items = state.sourcedAssessments.filter(
        (a) => a.matter_id === matterId || matterId === "m-1",
      );
      return jsonResponse({ items: structuredClone(items) });
    }

    const assessmentDetailMatch = path.match(
      /^\/v1\/matters\/([^/]+)\/assessments\/([^/]+)(?:\/(recheck))?$/,
    );
    if (assessmentDetailMatch) {
      const assessmentId = decodeURIComponent(assessmentDetailMatch[2]);
      const action = assessmentDetailMatch[3];
      const found = state.sourcedAssessments.find((a) => a.id === assessmentId);
      if (!found) return jsonResponse({ message: "Assessment revision not found" }, 404);
      if (method === "POST" && action === "recheck") {
        found.last_checked_at = new Date().toISOString();
        return jsonResponse({
          outcome: found.outcome,
          changed: false,
          wait_until: null,
          assessment: structuredClone(found),
        });
      }
      if (method === "GET" && !action) {
        return jsonResponse(structuredClone(found));
      }
    }

    // -----------------------------------------------------------------------
    // Wave 4: Held Assessments Review Inbox (/v1/reviews/held-assessments*)
    // -----------------------------------------------------------------------
    if (method === "GET" && path === "/v1/reviews/held-assessments") {
      const stateFilter = url.searchParams.get("state");
      const items = state.heldAssessments
        .filter((h) => !stateFilter || stateFilter === "all" || h.state === stateFilter)
        .map(({ exact_reply_text: text, citations: _c, live_recheck: _l, validation: _v, ...summary }) => ({
          ...summary,
          // Like the server: the opening sentence of the exact reply.
          reply_preview: previewOf(text),
        }));
      return jsonResponse({ items: structuredClone(items) });
    }

    const heldAssessmentMatch = path.match(
      /^\/v1\/reviews\/held-assessments\/([^/]+)(?:\/(recheck|approve|reject))?$/,
    );
    if (heldAssessmentMatch) {
      const reviewId = decodeURIComponent(heldAssessmentMatch[1]);
      const action = heldAssessmentMatch[2];
      const found = state.heldAssessments.find((h) => h.review_id === reviewId);
      if (!found) return jsonResponse({ message: "Held assessment review not found" }, 404);

      if (method === "GET" && !action) {
        return jsonResponse(structuredClone(found));
      }
      if (method === "POST" && action === "recheck") {
        return jsonResponse({
          review_id: found.review_id,
          state: found.state,
          valid: found.live_recheck.valid && found.state === "pending",
          reasons: found.live_recheck.reasons,
          invalidation_reason: found.invalidation_reason,
          evidence_hash: found.live_recheck.evidence_hash,
          reading_hash: found.live_recheck.reading_hash,
          assessment_hash: found.live_recheck.assessment_hash,
          recheck_token: found.recheck_token,
        });
      }
      if (method === "POST" && action === "approve") {
        const body = parseBody(init);
        if (
          body.expected_revision !== found.assessment_revision ||
          body.expected_assessment_hash !== found.assessment_hash ||
          body.expected_reply_text !== found.exact_reply_text
        ) {
          return jsonResponse({ message: "Exact revision, hash, and reply text are required." }, 409);
        }
        found.state = "approved";
        found.decided_by_user_id = "usr_9f2c71";
        found.decided_at = new Date().toISOString();
        return jsonResponse({
          review_id: found.review_id,
          state: found.state,
          assessment_revision_id: found.assessment_revision_id,
          assessment_revision: found.assessment_revision,
          assessment_hash: found.assessment_hash,
          exact_reply_hash: found.exact_reply_hash,
          decided_by_user_id: found.decided_by_user_id,
          decided_at: found.decided_at,
        });
      }
      if (method === "POST" && action === "reject") {
        const body = parseBody(init);
        const reason = String(body.reason ?? "").trim();
        if (!reason) return jsonResponse({ message: "Rejection reason is required." }, 422);
        found.state = "rejected";
        found.invalidation_reason = reason.slice(0, 128);
        found.decided_by_user_id = "usr_9f2c71";
        found.decided_at = new Date().toISOString();
        return jsonResponse({
          review_id: found.review_id,
          state: found.state,
          reason: found.invalidation_reason,
          decided_by_user_id: found.decided_by_user_id,
          decided_at: found.decided_at,
        });
      }
    }

    // -----------------------------------------------------------------------
    // Wave 4: Held Requests, Mandates, Shared Document Reads, Readings,
    // Contract Sets, Delegation
    // -----------------------------------------------------------------------
    const heldReqListMatch = path.match(/^\/v1\/inquiries\/([^/]+)\/held-requests$/);
    if (method === "GET" && heldReqListMatch) {
      const matterId = decodeURIComponent(heldReqListMatch[1]);
      return jsonResponse({
        held_requests: structuredClone(state.heldRequestsByMatter[matterId] ?? []),
      });
    }

    const heldReqWithdrawMatch = path.match(/^\/v1\/held-requests\/([^/]+)\/withdraw$/);
    if (method === "POST" && heldReqWithdrawMatch) {
      const hrId = decodeURIComponent(heldReqWithdrawMatch[1]);
      for (const list of Object.values(state.heldRequestsByMatter)) {
        const item = list.find((h) => h.id === hrId);
        if (item) {
          item.state = "withdrawn";
          item.revision = (item.revision ?? 1) + 1;
          return jsonResponse({ id: item.id, state: item.state, revision: item.revision });
        }
      }
      return jsonResponse({ message: "Held request not found" }, 404);
    }

    const mandatesListMatch = path.match(/^\/v1\/inquiries\/([^/]+)\/mandates$/);
    if (method === "GET" && mandatesListMatch) {
      const matterId = decodeURIComponent(mandatesListMatch[1]);
      return jsonResponse({
        mandates: structuredClone(state.mandatesByMatter[matterId] ?? []),
      });
    }

    const mandateRevokeMatch = path.match(/^\/v1\/mandates\/([^/]+)\/revoke$/);
    if (method === "POST" && mandateRevokeMatch) {
      const manId = decodeURIComponent(mandateRevokeMatch[1]);
      for (const list of Object.values(state.mandatesByMatter)) {
        const item = list.find((m) => m.id === manId);
        if (item) {
          item.state = "revoked";
          return jsonResponse(structuredClone(item));
        }
      }
      return jsonResponse({ message: "Mandate not found" }, 404);
    }

    const sharedDocReadMatch = path.match(/^\/v1\/recipients\/([^/]+)\/shared-documents\/read$/);
    if (method === "POST" && sharedDocReadMatch) {
      const body = parseBody(init);
      if (body.anchor_id) {
        return jsonResponse({
          kind: "excerpt",
          anchor_id: String(body.anchor_id),
          version_id: "v1",
          block_kind: "clause",
          block_ref: "Clause 4.5",
          page: 3,
          printed_page_label: "Page 3",
          quote: "The landlord must protect the deposit in an authorised scheme within 30 days.",
          quote_hash: HASH_B,
          screening_id: "scr1",
          screening_revision: 3,
          consent_id: "sc-1",
          consent_revision: 1,
        });
      }
      return jsonResponse({
        kind: "file",
        version_id: String(body.version_id ?? "v1"),
        document_id: "d1",
        sha256: HASH_A,
        detected_type: "application/pdf",
        page_count: 9,
        status: "ready",
        text_content:
          "ASSURED SHORTHOLD TENANCY AGREEMENT (PREVIEW)\nClause 4.2: Deposit is £1,450.\nClause 4.5: The landlord must protect the deposit within 30 days.",
        warnings: [],
        screening_id: "scr1",
        screening_revision: 3,
        consent_id: "sc-1",
        consent_revision: 1,
      });
    }

    const docReadingsMatch = path.match(
      /^\/v1\/matters\/([^/]+)\/documents\/([^/]+)\/readings(?:\/([^/]+)\/(confirm))?$/,
    );
    if (docReadingsMatch) {
      const docId = decodeURIComponent(docReadingsMatch[2]);
      const readingId = docReadingsMatch[3] ? decodeURIComponent(docReadingsMatch[3]) : null;
      const action = docReadingsMatch[4];
      const entry = state.readingsByDoc[docId] ?? {
        document_id: docId,
        document_version_id: "v1",
        ready_for_selection: true,
        blocked_reason: null,
        views: [{ view: "clean_text", available: true, reason: null, requires_revision_selection: false, selectable_revision_ids: [] }],
        revisions: [],
        extraction_version_id: "ext-1",
        document_sha256: HASH_A,
        extraction_hash: HASH_B,
        revision_map_hash: HASH_C,
        detected_features: [],
        omitted_features: [],
        unsupported_features: [],
        warnings: [],
        readings: [],
        default_view: "clean_text",
      };
      state.readingsByDoc[docId] = entry;
      if (method === "GET" && !readingId) return jsonResponse(structuredClone(entry));
      if (method === "POST" && !readingId) {
        const body = parseBody(init);
        const created = {
          id: `rd-preview-${++state.seq}`,
          document_id: docId,
          document_version_id: entry.document_version_id ?? "v1",
          extraction_version_id: entry.extraction_version_id ?? "ext-1",
          view: String(body.view ?? "clean_text"),
          state: "unconfirmed",
          state_reason: null,
          revision: 1,
          document_sha256: HASH_A,
          extraction_hash: HASH_B,
          revision_map_hash: HASH_C,
          reading_hash: HASH_D,
          selected_revision_ids: [],
          detected_features: [],
          omitted_features: [],
          unsupported_features: [],
          revision_metadata: [],
          alternative_anchor_ids: [],
          confirmed: false,
          confirmed_by_user_id: null,
          confirmed_at: null,
          supersedes_id: null,
        };
        entry.readings.unshift(created);
        return jsonResponse(structuredClone(created), 201);
      }
      if (method === "POST" && readingId && action === "confirm") {
        const rd = entry.readings.find((r) => r.id === readingId);
        if (!rd) return jsonResponse({ message: "Reading not found" }, 404);
        rd.confirmed = true;
        rd.state = "confirmed";
        rd.revision += 1;
        rd.confirmed_by_user_id = "usr_client_preview";
        rd.confirmed_at = new Date().toISOString();
        return jsonResponse(structuredClone(rd));
      }
    }

    // Questions answered from the person's own documents (never the law corpus).
    const docQuestionsMatch = path.match(/^\/v1\/matters\/([^/]+)\/document-questions$/);
    if (docQuestionsMatch) {
      const matterId = decodeURIComponent(docQuestionsMatch[1]);
      const list = (state.documentQuestionsByMatter[matterId] ??= []);
      if (method === "GET") return jsonResponse({ questions: structuredClone(list) });
      if (method === "POST") {
        const body = parseBody(init);
        const row = {
          id: `dq-preview-${++state.seq}`, matter_id: matterId, purpose: "question", state: "done",
          error_code: null, question: String(body.question ?? ""),
          document_version_ids: (body.document_version_ids as string[] | undefined) ?? [],
          result: {
            answer: "Clause 4.2 says the deposit is £1,450, and clause 4.5 says the landlord must protect it within 30 days.",
            found_in_documents: true,
            quotes: [{ document_id: "doc-preview-1", version_id: "v1", quote: "Clause 4.2: Deposit is £1,450.", start: 0, end: 30 }],
            limits: [], cut_short_document_ids: [],
          },
          created_at: new Date().toISOString(), updated_at: new Date().toISOString(),
        };
        list.unshift(row);
        return jsonResponse({ question: structuredClone(row) }, 201);
      }
    }
    const keyFactsMatch = path.match(/^\/v1\/matters\/([^/]+)\/documents\/([^/]+)\/key-facts$/);
    if (keyFactsMatch) {
      const row = {
        id: `kf-preview-${decodeURIComponent(keyFactsMatch[2])}`, matter_id: decodeURIComponent(keyFactsMatch[1]),
        purpose: "key_facts", state: "done", error_code: null, question: null, document_version_ids: ["v1"],
        result: { proposed: 0 }, created_at: null, updated_at: null,
      };
      return jsonResponse({ key_facts: row }, method === "POST" ? 202 : 200);
    }

    const contractSetMatch = path.match(
      /^\/v1\/matters\/([^/]+)\/contract-sets(?:\/([^/]+)\/(confirm))?$/,
    );
    if (contractSetMatch) {
      const matterId = decodeURIComponent(contractSetMatch[1]);
      const setId = contractSetMatch[2] ? decodeURIComponent(contractSetMatch[2]) : null;
      const action = contractSetMatch[3];
      const list = (state.contractSetsByMatter[matterId] ??= []);
      if (method === "GET" && !setId) return jsonResponse({ contract_sets: structuredClone(list) });
      if (method === "POST" && !setId) {
        const body = parseBody(init);
        const created: ContractSetView = {
          id: `cs-preview-${++state.seq}`,
          matter_id: matterId,
          state: "draft",
          state_reason: null,
          revision: 1,
          set_hash: HASH_C,
          members: Array.isArray(body.members)
            ? (body.members as Array<{ reading_version_id: string; role: string; label?: string | null }>).map((m) => ({
                reading_version_id: m.reading_version_id,
                role: m.role,
                label: m.label ?? null,
                reading_hash: HASH_D,
              }))
            : [],
          assertions: [],
          gaps: [],
          unresolved_conflicts: [],
          confirmed: false,
          confirmed_by_user_id: null,
          confirmed_at: null,
          supersedes_id: null,
          ready_for_advice: false,
        };
        list.unshift(created);
        return jsonResponse(structuredClone(created), 201);
      }
      if (method === "POST" && setId && action === "confirm") {
        const cs = list.find((s) => s.id === setId);
        if (!cs) return jsonResponse({ message: "Contract set not found" }, 404);
        cs.confirmed = true;
        cs.state = "confirmed";
        cs.ready_for_advice = true;
        cs.revision += 1;
        cs.confirmed_by_user_id = "usr_client_preview";
        cs.confirmed_at = new Date().toISOString();
        return jsonResponse(structuredClone(cs));
      }
    }

    const docDeleteMatch = path.match(/^\/v1\/matters\/([^/]+)\/documents\/([^/]+)$/);
    if (method === "DELETE" && docDeleteMatch) {
      return new Response(null, { status: 204 });
    }

    const delegationMatch = path.match(/^\/v1\/agents\/configs\/([^/]+)\/delegation$/);
    if (delegationMatch) {
      const configId = decodeURIComponent(delegationMatch[1]);
      const current =
        state.delegationPolicies[configId] ??
        ({ ...structuredClone(state.delegationPolicies.c3), config_id: configId } as DelegationPolicyView);
      state.delegationPolicies[configId] = current;
      if (method === "GET") return jsonResponse(structuredClone(current));
      if (method === "POST") {
        const body = parseBody(init);
        current.version += 1;
        if (body.policy && typeof body.policy === "object") {
          current.policy = body.policy as Record<string, unknown>;
        }
        if (body.workflow && typeof body.workflow === "object") {
          current.workflow = body.workflow as Record<string, unknown>;
        }
        return jsonResponse(structuredClone(current));
      }
    }

    // -----------------------------------------------------------------------
    // Wave 4: Operator Console (/v1/operator/*, /v1/capabilities*,
    // /v1/advisory/*, /v1/model-usage/*, /v1/verifications/*/decide)
    // -----------------------------------------------------------------------
    if (method === "GET" && (path === "/v1/operator/capabilities" || path === "/v1/capabilities")) {
      return jsonResponse(structuredClone(state.operatorCapabilities));
    }

    const verDecideMatch = path.match(/^\/v1\/verifications\/([^/]+)\/decide$/);
    if (method === "POST" && verDecideMatch) {
      const verId = decodeURIComponent(verDecideMatch[1]);
      const body = parseBody(init);
      const record: VerificationDecisionRecord = {
        id: verId,
        profile_id: "p1",
        check_type: "regulatory_roll",
        state: body.approve ? "verified" : "rejected",
        reviewer: "usr_operator_1",
        expires_at: body.approve ? ((body.expires_at as string | null) ?? "2027-12-31") : null,
      };
      return jsonResponse(record);
    }

    const opProfileMatch = path.match(/^\/v1\/operator\/profiles\/([^/]+)\/(suspend|lift)$/);
    if (method === "POST" && opProfileMatch) {
      const profId = decodeURIComponent(opProfileMatch[1]);
      const action = opProfileMatch[2];
      const body = parseBody(init);
      const record: OperatorProfileRecord = {
        id: profId,
        organisation_id: "f1",
        agent_id: "r1",
        agent_type: "firm",
        jurisdictions: ["England & Wales"],
        practice_areas: ["Housing"],
        languages: ["en"],
        publication_state: action === "suspend" ? "suspended" : "published",
        verified: true,
        paused_at: null,
        suspended_at: action === "suspend" ? new Date().toISOString() : null,
        suspension_reason: action === "suspend" ? String(body.reason ?? "Operator review") : null,
      };
      return jsonResponse(record);
    }

    if (
      method === "GET" &&
      (path === "/v1/operator/advisory-categories" || path === "/v1/advisory/categories")
    ) {
      const stateFilter = url.searchParams.get("state");
      const list = state.advisoryCategories
        .filter((c) => !stateFilter || stateFilter === "all" || c.state === stateFilter)
        .map(({ approvals: _a, transition_receipts: _r, ...summary }) => summary);
      return jsonResponse({ categories: structuredClone(list) });
    }

    if (
      method === "POST" &&
      (path === "/v1/operator/advisory-categories" ||
        path === "/v1/operator/advisory-categories/templates/services_contract_notice_options_v1")
    ) {
      const isTemplate = path.endsWith("services_contract_notice_options_v1");
      const body = parseBody(init);
      const created: AdvisoryCategoryDetail = {
        ...structuredClone(state.advisoryCategories[0]),
        id: `ac-preview-${++state.seq}`,
        category_key: isTemplate
          ? "services_contract_notice_options_v1"
          : String(body.category_key ?? `cat_${state.seq}`),
        title: isTemplate
          ? "Services Contract Notice Options (Template Draft)"
          : String(body.title ?? "New Advisory Category Draft"),
        state: "draft",
        revision: 1,
        approvals: [],
        transition_receipts: [],
      };
      state.advisoryCategories.unshift(created);
      return jsonResponse(structuredClone(created), 201);
    }

    const advCatMatch = path.match(
      /^\/v1\/(?:operator\/advisory-categories|advisory\/categories)\/([^/]+)(?:\/(approvals|transitions|receipts))?$/,
    );
    if (advCatMatch) {
      const catId = decodeURIComponent(advCatMatch[1]);
      const sub = advCatMatch[2];
      const cat = state.advisoryCategories.find((c) => c.id === catId);
      if (!cat) return jsonResponse({ message: "Advisory category not found" }, 404);
      if (method === "GET" && !sub) return jsonResponse(structuredClone(cat));
      if (method === "GET" && sub === "receipts") {
        return jsonResponse({ receipts: structuredClone(cat.transition_receipts) });
      }
      if (method === "PATCH" && !sub) {
        const body = parseBody(init);
        if (typeof body.title === "string") cat.title = body.title;
        cat.revision += 1;
        return jsonResponse(structuredClone(cat));
      }
      if (method === "POST" && sub === "approvals") {
        const body = parseBody(init);
        const kind = (body.kind === "activation" ? "activation" : "pilot_entry") as
          | "pilot_entry"
          | "activation";
        const approvalId = `apr-${++state.seq}`;
        cat.approvals.unshift({
          id: approvalId,
          kind,
          approver_user_id: "usr_operator_1",
          current: true,
          content_hash: cat.content_hash,
          evaluation_evidence_hash: cat.evaluation_evidence_hash,
          verified_scope: { jurisdictions: cat.scope.jurisdictions },
          statement: String(body.statement ?? "Approved in preview"),
          evidence_refs: Array.isArray(body.evidence_refs) ? (body.evidence_refs as string[]) : [],
          recorded_at: new Date().toISOString(),
        });
        return jsonResponse({
          id: approvalId,
          kind,
          content_hash: cat.content_hash,
          evaluation_evidence_hash: cat.evaluation_evidence_hash,
          verified_scope: { jurisdictions: cat.scope.jurisdictions },
          state_changed: false,
        });
      }
      if (method === "POST" && sub === "transitions") {
        const body = parseBody(init);
        const priorState = cat.state;
        const target = String(body.target ?? "suspended");
        cat.state = target;
        cat.state_reason = typeof body.reason === "string" ? body.reason : null;
        cat.revision += 1;
        cat.transition_receipts.unshift({
          id: `rcpt-${++state.seq}`,
          category_version_id: cat.id,
          category_key: cat.category_key,
          category_version: cat.version,
          prior_state: priorState,
          resulting_state: target,
          operator_user_id: "usr_operator_1",
          roadmap_approval_record_ids: Array.isArray(body.roadmap_approval_record_ids)
            ? (body.roadmap_approval_record_ids as string[])
            : [],
          qualified_approvers: cat.qualified_approvers,
          category_hash: cat.content_hash,
          evaluation_hash: cat.evaluation_evidence_hash,
          producing_pipeline_hash: cat.producing_pipeline_hash,
          reason: cat.state_reason,
          receipt_hash: HASH_D,
          created_at: new Date().toISOString(),
        });
        return jsonResponse(structuredClone(cat));
      }
    }

    const advReceiptGetMatch = path.match(/^\/v1\/operator\/advisory-category-receipts\/([^/]+)$/);
    if (method === "GET" && advReceiptGetMatch) {
      const receiptId = decodeURIComponent(advReceiptGetMatch[1]);
      for (const cat of state.advisoryCategories) {
        const found = cat.transition_receipts.find((r) => r.id === receiptId);
        if (found) return jsonResponse(structuredClone(found));
      }
      return jsonResponse({ message: "Receipt not found" }, 404);
    }

    const advAdmissionMatch = path.match(
      /^\/v1\/(?:operator\/advice-admissions|advisory\/admissions)\/([^/]+)$/,
    );
    if (method === "GET" && advAdmissionMatch) {
      const decisionId = decodeURIComponent(advAdmissionMatch[1]);
      const decision: AdviceAdmissionDecisionView = {
        id: decisionId,
        plan_id: "rp-preview-1",
        run_number: 1,
        kind: "pilot_admission",
        decision: "held_for_lawyer_review",
        category_key: "ew_housing_deposit_info_v1",
        category_version: 1,
        category_hash: HASH_A,
        predicates: { currentness_verified: true, scope_matched: true },
        boundary: { requires_human_review: true },
        per_issue: { "iss-1": "verified" },
        bound_authority: { scope: "legal_orientation" },
        effective_authority: { scope: "legal_orientation" },
        autonomous_release_enabled: false,
        generator_version: "gen-1.2.0",
        validator_version: "val-1.2.0",
        prompt_version: "prm-1.1.0",
        input_hash: HASH_B,
        output_hash: HASH_C,
        note: "Preview advice admission record.",
      };
      return jsonResponse(decision);
    }

    if (
      method === "GET" &&
      (path === "/v1/operator/model-usage" || path === "/v1/model-usage")
    ) {
      const receipts = Object.values(state.modelUsageDetails).map(
        ({ worker: _w, resolution: _r, ...receipt }) => receipt,
      );
      return jsonResponse({ receipts: structuredClone(receipts), next_after_id: null });
    }

    const modelUsageMatch = path.match(
      /^\/v1\/(?:operator\/)?model-usage\/([^/]+)(?:\/(resolve|observations|allocation|repair-preview|repair|repairs|dispute|dispute-history))?$/,
    );
    if (modelUsageMatch) {
      const callId = decodeURIComponent(modelUsageMatch[1]);
      const action = modelUsageMatch[2];
      const detail = state.modelUsageDetails[callId];
      if (!detail) return jsonResponse({ message: "Model usage record not found" }, 404);

      if (method === "GET" && !action) {
        return jsonResponse(structuredClone(detail));
      }
      if (method === "GET" && action === "observations") {
        return jsonResponse({
          observations: structuredClone(state.modelUsageObservations[callId] ?? []),
          next_after_id: null,
        });
      }
      if (method === "POST" && action === "resolve") {
        const body = parseBody(init);
        const outcome = (body.outcome as ModelUsageResolutionRecord["outcome"]) ?? "retain_ceiling";
        const tokens =
          outcome === "no_execution"
            ? 0
            : Number(body.input_tokens ?? detail.counted_input_tokens) +
              Number(body.output_tokens ?? 0);
        const rec: ModelUsageResolutionRecord = {
          id: `res-${++state.seq}`,
          call_id: callId,
          resolved_by_user_id: "usr_operator_1",
          created_at: new Date().toISOString(),
          outcome,
          receipt_snapshot_hash: detail.snapshot,
          evidence_reference: String(body.evidence_reference ?? "preview-evidence"),
          evidence_sha256: String(body.evidence_sha256 ?? HASH_A),
          reported_input_tokens:
            body.input_tokens !== undefined ? Number(body.input_tokens) : null,
          reported_output_tokens:
            body.output_tokens !== undefined ? Number(body.output_tokens) : null,
          tokens_accounted: tokens,
          cost_accounted_usd_nanos: outcome === "no_execution" ? 0 : detail.reserved_cost_usd_nanos,
        };
        detail.state = "resolved";
        detail.accounted_tokens = rec.tokens_accounted;
        detail.accounted_cost_usd_nanos = rec.cost_accounted_usd_nanos;
        detail.resolution = rec;
        return jsonResponse(structuredClone(rec));
      }
      if (action === "allocation") {
        const { snapshot, worker, resolution: _r, ...receipt } = detail;
        if (method === "GET") {
          const inspection: ModelAllocationInspection = {
            receipt,
            bindings: [["user", "user:00000000000000000000000000000001", "2026-11-21"]],
            worker: {
              id: detail.job_id,
              kind: "conversation_step",
              state: worker?.state ?? "released",
              lease_token: worker?.lease_token ?? detail.lease_token,
              lease_expires_at: worker?.lease_expires_at ?? null,
            },
            snapshot,
            reconstruction: null,
          };
          return jsonResponse(structuredClone(inspection));
        }
        if (method === "POST") {
          const body = parseBody(init);
          const rec: ModelAllocationReconstructionRecord = {
            id: `alloc-${++state.seq}`,
            call_id: callId,
            resolved_by_user_id: "usr_operator_1",
            created_at: new Date().toISOString(),
            receipt_snapshot_hash: snapshot,
            evidence_reference: String(body.evidence_reference ?? "preview-alloc"),
            evidence_sha256: String(body.evidence_sha256 ?? HASH_A),
            scope_snapshot: "user:00000000000000000000000000000001",
            scope_snapshot_hash: HASH_B,
            tokens_reserved: detail.reserved_tokens,
            cost_reserved_usd_nanos: detail.reserved_cost_usd_nanos,
            tokens_accounted: detail.accounted_tokens ?? detail.reserved_tokens,
            cost_accounted_usd_nanos: detail.accounted_cost_usd_nanos ?? detail.reserved_cost_usd_nanos,
          };
          return jsonResponse(rec);
        }
      }
      if (method === "POST" && action === "repair-preview") {
        const { snapshot, worker, resolution: _r, ...receipt } = detail;
        const zero = {
          tokens_reserved: 0,
          cost_reserved_usd_nanos: 0,
          tokens_used: detail.reserved_tokens,
          cost_accounted_usd_nanos: detail.reserved_cost_usd_nanos,
        };
        const previewRes: AccountingRepairPreview = {
          schema: "accounting_repair_preview.v1",
          source: {
            receipt,
            bindings: [["user", "user:00000000000000000000000000000001", "2026-11-21"]],
            worker: {
              id: detail.job_id,
              kind: "conversation_step",
              state: worker?.state ?? "released",
              lease_token: worker?.lease_token ?? detail.lease_token,
              lease_expires_at: worker?.lease_expires_at ?? null,
            },
          },
          original_scope_hash: HASH_A,
          bindings_after: [["user", "user:00000000000000000000000000000001", "2026-11-21"]],
          tasks: [],
          allowances: [
            {
              id: "allow-preview-1",
              scope_key: "user:00000000000000000000000000000001",
              period_start: "2026-11-21",
              max_tokens: 500_000,
              max_cost_usd_nanos: 7_500_000_000,
              before: zero,
              ledger_floor: zero,
              after: zero,
              ledger_hash: HASH_C,
              receipt_count: 1,
            },
          ],
          grants_execution: false,
          snapshot,
        };
        return jsonResponse(previewRes);
      }
      if (method === "POST" && action === "repair") {
        const body = parseBody(init);
        const rec: AccountingRepairRecord = {
          id: `rep-${++state.seq}`,
          call_id: callId,
          client_operation_id: String(body.client_operation_id ?? `op-rep-${state.seq}`),
          actor_user_id: "usr_operator_1",
          created_at: new Date().toISOString(),
          evidence_reference: String(body.evidence_reference ?? "preview-repair"),
          evidence_sha256: String(body.evidence_sha256 ?? HASH_A),
          before_snapshot: detail.snapshot,
          before_hash: HASH_A,
          result_snapshot: HASH_B,
          result_hash: HASH_C,
        };
        (state.accountingRepairs[callId] ??= []).unshift(rec);
        return jsonResponse(structuredClone(rec));
      }
      if (method === "GET" && action === "repairs") {
        return jsonResponse({
          repairs: structuredClone(state.accountingRepairs[callId] ?? []),
          next_after_id: null,
        });
      }
      if (action === "dispute") {
        const { snapshot, worker, resolution, ...receipt } = detail;
        if (method === "GET") {
          const insp: UsageDisputeInspection = {
            schema: "usage_dispute_inspection.v1",
            source: {
              receipt,
              bindings: [["user", "user:00000000000000000000000000000001", "2026-11-21"]],
              worker: {
                id: detail.job_id,
                kind: "conversation_step",
                state: worker?.state ?? "released",
                lease_token: worker?.lease_token ?? detail.lease_token,
                lease_expires_at: worker?.lease_expires_at ?? null,
              },
            },
            resolution: resolution ?? {
              id: "res-init",
              call_id: callId,
              resolved_by_user_id: "usr_operator_1",
              created_at: "2026-11-21T08:00:00Z",
              outcome: "retain_ceiling",
              receipt_snapshot_hash: snapshot,
              evidence_reference: "initial",
              evidence_sha256: HASH_A,
              reported_input_tokens: null,
              reported_output_tokens: null,
              tokens_accounted: detail.reserved_tokens,
              cost_accounted_usd_nanos: detail.reserved_cost_usd_nanos,
            },
            observations: { count: (state.modelUsageObservations[callId] ?? []).length, hash: HASH_B },
            previous: null,
            tasks: [],
            allowances: [],
            grants_execution: false,
            snapshot,
          };
          return jsonResponse(insp);
        }
        if (method === "POST") {
          const body = parseBody(init);
          const history = (state.usageDisputeHistory[callId] ??= []);
          const decision: UsageDisputeDecision = {
            id: `disp-${++state.seq}`,
            call_id: callId,
            resolution_id: resolution?.id ?? "res-init",
            revision: history.length + 1,
            client_operation_id: String(body.client_operation_id ?? `op-disp-${state.seq}`),
            actor_user_id: "usr_operator_1",
            created_at: new Date().toISOString(),
            outcome: (body.outcome as "reported_usage" | "retain_ceiling") ?? "retain_ceiling",
            reported_input_tokens:
              body.input_tokens !== undefined ? Number(body.input_tokens) : null,
            reported_output_tokens:
              body.output_tokens !== undefined ? Number(body.output_tokens) : null,
            tokens_covered: detail.reserved_tokens,
            cost_covered_usd_nanos: detail.reserved_cost_usd_nanos,
            evidence_reference: String(body.evidence_reference ?? "preview-dispute"),
            evidence_sha256: String(body.evidence_sha256 ?? HASH_A),
            before_snapshot: snapshot,
            before_hash: HASH_A,
            result_snapshot: HASH_B,
            result_hash: HASH_C,
          };
          history.unshift(decision);
          return jsonResponse({
            decision: structuredClone(decision),
            current_state: "resolved",
            allocation_state: "reconciled",
          });
        }
      }
      if (method === "GET" && action === "dispute-history") {
        return jsonResponse({
          decisions: structuredClone(state.usageDisputeHistory[callId] ?? []),
          next_after_revision: null,
        });
      }
    }

    const opCapSuspendMatch = path.match(
      /^\/v1\/operator\/legal-agents\/capabilities\/([^/]+)\/suspend$/,
    );
    if (method === "POST" && opCapSuspendMatch) {
      const capId = decodeURIComponent(opCapSuspendMatch[1]);
      const body = parseBody(init);
      const summary: CapabilitySuspensionSummary = {
        capability_id: capId,
        version_key: `${capId}:v1`,
        task_type: (body.task_type as string | null) ?? null,
        state: "suspended",
        suspended_at: new Date().toISOString(),
        suspended_by_subject: "usr_operator_1",
        reason: String(body.reason ?? "Operator suspension"),
        affected_instance_count: 1,
        paused_work_order_count: 1,
      };
      return jsonResponse(summary);
    }

    // Conflict screening inbox (full ScreeningInbox preview matching ScreenerInboxItem & ScreenerScreeningDetail)
    if (method === "GET" && path === "/v1/conflict-screenings/inbox") {
      return jsonResponse({
        screenings: [
          {
            id: "scr-preview-1",
            recipient_agent_id: "ag-prof-1",
            state: "requested",
            revision: 1,
            party_count: 2,
            requested_at: "2026-11-20T14:10:00Z",
            expires_at: "2026-12-20T14:10:00Z",
          },
        ],
      });
    }
    const scrDetailMatch = path.match(/^\/v1\/conflict-screenings\/([^/]+)$/);
    if (method === "GET" && scrDetailMatch) {
      const screeningId = decodeURIComponent(scrDetailMatch[1]);
      return jsonResponse({
        id: screeningId,
        role: "screener",
        recipient_agent_id: "ag-prof-1",
        state: "requested",
        effective_state: "requested",
        revision: 1,
        package: {
          purpose: "housing_deposit",
          parties: [
            ["counterparty", "Northgate Lettings Ltd (Preview)"],
            ["client", "Jordan Ellis (Preview)"],
          ],
        },
        package_hash: HASH_A,
        expires_at: "2026-12-20T14:10:00Z",
        reason_code: null,
        permitted_purpose: "consultation_request",
        files_allowed: false,
      });
    }
    const scrDecideMatch = path.match(/^\/v1\/conflict-screenings\/([^/]+)\/decisions$/);
    if (method === "POST" && scrDecideMatch) {
      const screeningId = decodeURIComponent(scrDecideMatch[1]);
      const body = parseBody(init);
      const decision = String(body.decision ?? "clear");
      const nextState =
        decision === "start_review"
          ? "in_review"
          : decision === "clear"
            ? "cleared"
            : decision === "conflict"
              ? "conflicted"
              : "needs_information";
      return jsonResponse({
        id: screeningId,
        state: nextState,
        effective_state: nextState,
        revision: Number(body.expected_revision ?? 1) + 1,
        decision,
        reason_code: body.reason_code ?? null,
        permitted_purpose: body.permitted_purpose ?? "consultation_request",
        files_allowed: Boolean(body.files_allowed ?? false),
      });
    }

    return null;
  };
}

let originalFetch: typeof fetch | null = null;

// Like the server's held-assessment list: the reply's first sentence, at most
// 140 characters, ending on a whole word with an ellipsis when cut.
function previewOf(text: string): string {
  const first = text.replace(/\s+/g, " ").trim().split(/(?<=[.?!]) /)[0];
  if (first.length <= 140) return first;
  const cut = first.slice(0, 139);
  return `${(cut.includes(" ") ? cut.slice(0, cut.lastIndexOf(" ")) : cut).replace(/[ ,;:]+$/, "")}…`;
}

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
