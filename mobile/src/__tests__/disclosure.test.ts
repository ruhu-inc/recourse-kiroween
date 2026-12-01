// Tests for shared lawyer directory and exact disclosure preview / consent
// rules in packages/core/src/disclosure.ts and contactSend.ts.
import type { LawyerMatches, MandatePreview } from "@recourse/core/api";
import {
  isPreviewChanged,
  keptSelection,
  sendConfirmed,
  type ContactApi,
  type SendAttempt,
} from "@recourse/core/contactSend";
import {
  budgetsAvailable,
  DISCLOSURE_COPY,
  directorySummaryLine,
  hadSomethingToMatch,
  requestSummaryLine,
} from "@recourse/core/disclosure";

const basePreview: MandatePreview = {
  preview_hash: "pv_abc123",
  grantee_agent_id: "agent-me",
  matter_id: "m-1",
  goal: "Ask whether they handle this",
  question: "Do you handle deposit claims?",
  message_types: ["service_query"],
  recipients: [
    {
      agent_id: "r1",
      display_name: "Hale & Okafor Housing Desk",
      agent_type: "firm",
      owner_display_name: "Hale & Okafor LLP",
      verified: true,
      jurisdictions: ["England & Wales"],
      practice_areas: ["Housing"],
    },
  ],
  jurisdiction: "England & Wales",
  shared_facts: [
    { key: "deposit_amount", value: "£1,450", confirmation_state: "confirmed" },
    { key: "tenancy_type", value: "Assured shorthold", confirmation_state: "confirmed" },
  ],
  max_messages: 1,
  max_hop_depth: 1,
  max_tokens: 24000,
  max_model_calls: 3,
  max_cost_usd_nanos: 40_000_000,
};

describe("packages/core/disclosure", () => {
  test("formats exact disclosure preview wording identically to web", () => {
    expect(budgetsAvailable(basePreview)).toBe(true);
    expect(budgetsAvailable({ ...basePreview, max_cost_usd_nanos: -1 })).toBe(false);
    expect(requestSummaryLine(basePreview, new Set())).toBe(
      "To Hale & Okafor Housing Desk: your question and the jurisdiction only.",
    );
    expect(requestSummaryLine(basePreview, new Set(["deposit_amount"]))).toBe(
      "To Hale & Okafor Housing Desk: your question, the jurisdiction and 1 fact.",
    );
    expect(DISCLOSURE_COPY.whatHappensRecipient(basePreview)).toBe(
      "Your agent asks your question to Hale & Okafor Housing Desk, in at most 1 message.",
    );
    expect(DISCLOSURE_COPY.whatHappensCap(40_000_000)).toContain("$0.04");
  });

  test("directory summary and empty-state matching rules", () => {
    const empty: LawyerMatches = {
      matches: [],
      matter_id: null,
      matter_topic: null,
      matter_jurisdiction: null,
      query: "",
    };
    expect(hadSomethingToMatch(empty)).toBe(false);
    expect(hadSomethingToMatch({ ...empty, query: "housing" })).toBe(true);
    expect(
      directorySummaryLine(
        {
          ...empty,
          query: "housing",
          matches: [
            {
              agent_id: "r1",
              profile_id: "p1",
              display_name: "Hale & Okafor",
              owner_display_name: "Hale & Okafor LLP",
              jurisdictions: ["England & Wales"],
              practice_areas: ["Housing"],
              verified: true,
              reasons: [],
            },
          ],
        },
        null,
      ),
    ).toBe("1 lawyer or firm for “housing”.");
  });
});

describe("packages/core/contactSend exact consent enforcement", () => {
  test("refuses to grant silently when a fact value changed since preview", async () => {
    const changed: MandatePreview = {
      ...basePreview,
      shared_facts: [{ key: "deposit_amount", value: "£2,000", confirmation_state: "confirmed" }],
    };
    const fakeApi: ContactApi = {
      previewMandate: jest.fn(async () => changed),
      grantMandate: jest.fn(),
      openThread: jest.fn(),
      sendMessage: jest.fn(),
    };
    const attempt: { current: SendAttempt | null } = { current: null };

    let caught: unknown;
    try {
      await sendConfirmed(fakeApi, attempt, {
        agentId: "agent-me",
        matterId: "m-1",
        shown: basePreview,
        chosenKeys: ["deposit_amount"],
        goal: basePreview.goal,
        question: basePreview.question,
      });
    } catch (e) {
      caught = e;
    }

    expect(isPreviewChanged(caught)).toBe(true);
    expect(fakeApi.grantMandate).not.toHaveBeenCalled();
    // Changed fact is unticked automatically when reloading preview.
    expect(keptSelection(basePreview, changed, new Set(["deposit_amount"]))).toEqual(new Set());
  });
});
