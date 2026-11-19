# Design Document
## Overview
Billing lets a professional charge a client a fixed price for a named piece of work. The professional's agent drafts the quote. A lawyer approves the exact quote. The client accepts the exact amount. Acceptance issues an invoice. The work starts when the invoice is paid.

None of this is built. This design describes the target, names the existing mechanisms it reuses, and lists what is missing. It follows the owner's direction of 2026-11-14 (D51).

Four rules shape everything else:
1. **People decide money.** An agent drafts and reports. Only a person approves a quote, accepts one, confirms a payment or decides a refund (Requirement 1.4).
2. **The exact thing is approved.** Approval and acceptance are bound to a quote revision's hash, as review and consent already are elsewhere in the product.
3. **Payment is not authority.** A paid invoice releases held work and nothing else. Every gate still decides for itself (Requirement 7.3).
4. **The payment step is replaceable.** How an invoice becomes `paid` can change from a professional's confirmation to a payment provider without changing any other rule (Requirement 6.8).
## Architecture
### Flow
```
professional agent        drafts a quote revision (private to the firm)
        │
Approver (a lawyer)       approves the exact revision ──► quote sent
        │
client                    sees amount, work, payee, terms ──► accepts or declines
        │  (acceptance and invoice in one transaction)
invoice: issued ─────────► work held for payment
        │
payment step              manual confirmation  |  provider payment
        │
invoice: paid ───────────► hold released ──► work runs through every existing gate ──► delivery, receipt
```
### Quote states
```
draft ──► awaiting_approval ──► approved ──► sent ──► accepted
   │              │                 │          ├──► declined
   │              └──► rejected     │          ├──► expired
   └──► withdrawn ◄──────────────────┴──────────┴──► superseded (a new revision exists)
```
A change to a bound field always makes a new revision and voids the earlier revision's approval. Only `sent` can be accepted, and only while unexpired and still approved.
### Invoice states
```
issued ──► paid ──► partly_refunded ──► refunded
   │         └────────────────────────► refunded
   └──► void   (unpaid at the due date, or corrected and reissued)
```
Every change is an append-only event with the actor and the time. An invoice is never edited.
### The hold
Quoted work is held while its invoice is unpaid. The hold reuses the durable runtime's waiting state: the professional task for the quoted work waits on a billing condition, makes no model call and dispatches no work order. When the invoice becomes `paid`, the release revalidates the quote, the acceptance, the task state, cancellation and every authority the work needs, then continues under the original identity. A hold that reaches its due date expires and starts nothing.

The hold is separate from the screening hold of `screening-and-consultation`. Both must clear before substantive work proceeds, and neither clears the other. A paid invoice never opens the Gate.
### The payment step
The step is an interface with one job: report, for one invoice, a verified `paid` result with a Payment record, or a refund with a Refund record.

| Step | How `paid` is reached | Needs |
|---|---|---|
| Manual confirmation | An authorised member of the Payee records the amount received and a reference. The client is told how to pay the professional directly and sees when receipt was confirmed | The two billing permissions. No provider, no country decision |
| Provider payment | The provider reports a verified result for the exact invoice and amount, under one stable payment identity. Uncertain results are reconciled, never retried blindly | A chosen provider, a launch country, the outbox dispatcher (`durable-runtime` task 3), secrets, and a live check |

Manual confirmation is honest about what it is: the platform records a professional's statement and handles no money. It is the recommended first step (Open question 1). Provider payment is an external effect and therefore goes through the fenced outbox with a receipt and reconciliation, like every other external effect.
### Where quotes come from
A quote is a typed draft, like a prepared reply. The professional agent proposes it from the firm's services and, where legal agents will do the work, from a work plan's estimate (`legal-agents` Requirement 14). The estimate is the firm's internal cost; the amount on the quote is a price the professional sets or confirms. The two are stored apart and only the price is ever shown to the client.

The amount, Payee, currency and scope come only from the draft's typed fields and the Approver's decision. Client messages and documents are data and cannot set them.
### What the client sees
The client meets billing in the matter timeline and on a quote screen: the Payee by safe name and handle, the work with inclusions and exclusions, the total and currency, tax lines, terms, how and when payment is due, what happens if the work is not delivered, and the expiry. The screen offers Accept and Decline with no default and no urgency. After acceptance the matter shows the invoice, its state, who recorded payment, and later the delivery.

The existing sharing consent keeps its "No payment authority" line. That stays true: acceptance of a quote is the only place a client agrees to a charge.
## Components and Interfaces
### Proposed routes
These are proposed contracts, not deployed interfaces. Every route is refused with a typed unavailable response while billing is disabled (Requirement 16.1).

| Route | Job | Authority |
|---|---|---|
| `POST /v1/quotes` | Create or revise a draft quote | The professional agent, or a member of the Payee with matter access |
| `GET /v1/quotes/{id}` | Read a quote with its live state | The firm's authorised members; the client once it is sent |
| `POST /v1/quotes/{id}/approve`, `/reject` | Approve or reject the exact revision | A member holding the quote-approval permission; expected revision |
| `POST /v1/quotes/{id}/withdraw` | Withdraw a quote before acceptance | The firm's authorised members |
| `POST /v1/quotes/{id}/accept`, `/decline` | Accept or decline the exact revision | The client who owns the matter; quote hash; operation id |
| `GET /v1/invoices/{id}` | Read an invoice, its events, payment and refunds | The payer and the Payee's authorised members |
| `GET /v1/invoices/{id}/document`, `/receipt` | Download the invoice or the receipt | As above |
| `POST /v1/invoices/{id}/confirm-payment` | Manual confirmation | A member holding the payment permission; amount and reference |
| `POST /v1/invoices/{id}/refunds` | Record a refund | A member holding the payment permission |
| `POST /v1/invoices/{id}/disputes` | Raise a billing dispute | The payer |
| `POST /v1/billing/provider/webhook` | Provider payment result | The provider's verified signature only |
| `GET /v1/billing/settings`, `PUT …` | Turn billing on for an agent; choose the payment step and terms | The firm owner |
### Planned modules
| Module (proposed) | Job |
|---|---|
| `app/models/billing.py` | Quote, revision, approval, acceptance, invoice, payment, refund, dispute, events |
| `app/services/quotes.py` | Drafting, canonical hash, state machine, approval and acceptance |
| `app/services/invoices.py` | Issue, numbering, state changes, receipt |
| `app/services/payment_steps.py` | The step interface, manual confirmation and, later, the provider adapter |
| `app/services/billing_hold.py` | Hold and release of quoted work |
| `app/api/billing.py` | The routes above |
| `frontend/src/components/QuoteView.tsx`, `InvoiceView.tsx` and the console's Billing tab | Client and professional screens |
### What is reused, not rebuilt
| Need | Existing owner |
|---|---|
| The review inbox and exact, hash-bound approval | `professional-agent-runtime` |
| Preview, canonical hash and stale refusal | `consent-and-agent-network` (the mandate preview is the pattern) |
| Waiting without work, release under the original identity | `durable-runtime` |
| External effects with receipts and reconciliation | `durable-runtime` outbox dispatcher (task 3) |
| Timeline events and the words shown to the client | `consent-and-agent-network`, `personal-agent` |
| In-app notifications | `operations` task 17 |
| Permissions and safe names | `identity-and-organisations` |
| Estimates and the hold on work orders | `legal-agents` task 5.4 |
| Retention classes, capability report, Problem body, operator action record | `operations` |
## Data Models
All are planned. Names are proposals for the owning tasks. Amounts are integers in the currency's minor unit.

| Entity | Fields and invariants |
|---|---|
| `Quote` | Id, matter, client, Payee principal and agent, current revision, state, created by (agent or person) |
| `QuoteRevision` | Quote, revision, quoted work (description, inclusions, exclusions), amount, currency, tax lines, terms version, expiry, optional work-plan revision, internal estimate reference (never client-visible), hash. Immutable |
| `QuoteApproval` | Quote revision and hash, approver's person id, decision (`approved` or `rejected`), reason, time. At most one current approval per revision |
| `QuoteAcceptance` | Quote revision and hash, client, matter, operation id, time. Unique per revision |
| `Invoice` | Number (unique per Payee), payer, Payee, amount, currency, tax lines, quoted work, quote revision and hash, issue and due dates, state. Immutable except state |
| `InvoiceEvent` | Invoice, kind, actor, time, reason. Append-only |
| `PaymentRecord` | Invoice, step (`manual` or `provider`), amount, currency, time, recorded by, reference, provider payment identity where present. One per invoice |
| `RefundRecord` | Invoice, amount, reason, actor, time, reference |
| `BillingDispute` | Invoice, client's reason, state, time |
| `BillingSettings` | Agent, enabled flag, payment step, payment instructions for manual confirmation, terms version, default due period |

Existing records gain little: the professional task for quoted work carries the quote and invoice ids and a billing wait condition; a delivered reply or package links to the quote.
## Key invariants
| # | Invariant | Where it will be enforced |
|---|---|---|
| 1 | No quote reaches a client without a person's approval of that exact revision | `quotes.send` checks the current approval's hash |
| 2 | An acceptance and its invoice exist together or not at all | One transaction; unique acceptance per revision |
| 3 | No agent approves, accepts, confirms a payment or decides a refund | Route authority by principal type |
| 4 | An invoice is never edited | No update path; void and reissue |
| 5 | `paid` needs a Payment record for the exact amount | `payment_steps` and a database check |
| 6 | Quoted work makes no model call and dispatches nothing while unpaid | `billing_hold` on the task; checked at admission |
| 7 | Payment opens no gate | No gate reads billing state |
| 8 | The client never pays more than the accepted amount for the quoted work | One invoice per acceptance; further work needs a new quote |
| 9 | Billing records hold no matter narrative | Typed fields; validation on invoice lines and provider metadata |
| 10 | Billing is off unless explicitly enabled | Router mounted behind the capability state |
## Correctness Properties
A property is a statement that must hold for every valid input, checked by a generated test where one is practical.
### Property 1: Approval is exact
*For any* quote, a revision is sent only if a person with the approval permission approved that revision's hash, and any change to a bound field leaves the new revision unapproved.
**Validates: Requirements 3.1, 3.2, 3.5, 3.6**
### Property 2: Acceptance is exact and single
*For any* number of accept requests, at most one Acceptance and one invoice exist per revision, and an accept request whose hash is not the current approved, sent, unexpired revision creates neither.
**Validates: Requirements 4.2, 4.6, 4.7, 5.1**
### Property 3: Consents do not substitute
*For any* combination of mandate, sharing consent, Screening consent, Substantive consent, Direct-chat grant and package approval, no invoice exists without a quote Acceptance, and an Acceptance satisfies none of them.
**Validates: Requirements 4.3, 4.8, 7.3**
### Property 4: Only people move money
*For any* request from a personal, professional or legal agent to approve, accept, confirm a payment or record a refund, the request is refused and no record is written.
**Validates: Requirements 1.3, 1.4, 6.2, 9.4**
### Property 5: Paid means paid
*For any* invoice, the state is `paid` only if exactly one Payment record exists whose amount and currency equal the invoice's, and a repeated or mismatched report changes nothing.
**Validates: Requirements 6.1, 6.4, 6.6, 6.7**
### Property 6: No work before payment
*For any* accepted quote whose invoice is not `paid`, no work order for the quoted work is dispatched and no model call is made for it; after `paid`, release happens once, under the original identity.
**Validates: Requirements 7.1, 7.2, 7.5**
### Property 7: Payment is not authority
*For any* gate decision (screening, consent, work-order authority, release, review), the decision with a paid invoice equals the decision without one.
**Validates: Requirements 7.3, 13.5**
### Property 8: The price holds
*For any* quoted work, the total charged to the client equals the accepted amount, whatever the firm's internal spend, and work beyond the quoted scope does not start without a new accepted quote.
**Validates: Requirements 10.1, 10.2, 10.5, 11.4**
### Property 9: Records are append-only and whole
*For any* sequence of billing acts including failures and retries, no quote revision, approval, acceptance, invoice, payment or refund is deleted or altered, and no paid invoice lacks a Payment record.
**Validates: Requirements 5.3, 18.1, 18.2, 18.4**
### Property 10: Billing records are content-free
*For any* invoice, payment reference, provider payload, notification, log line and URL, no fact value, document name, quotation or third-party name appears.
**Validates: Requirements 12.2, 12.3, 14.3**
### Property 11: Off means off
*For any* environment in which billing is not enabled, every billing route returns the typed unavailable response and writes nothing.
**Validates: Requirements 16.1, 16.2**
## Error Handling
Refusals use the Problem body of `operations` Requirement 12 with stable codes.

| Situation | Result |
|---|---|
| Billing disabled | 503 `billing_unavailable`; nothing written |
| Caller is an agent on a people-only route | 403 `person_required` |
| Caller not authorised for the quote or invoice | 404, with no sign that it exists |
| Approval or acceptance against a stale revision | 409 `stale_quote`, naming the current revision |
| Accepting an expired, withdrawn, superseded or unapproved quote | 409 `quote_not_open` |
| Repeated acceptance or payment report | The original result is returned |
| Payment amount differs from the invoice | 409 `amount_mismatch`; the invoice stays `issued` |
| Uncertain provider result | The invoice stays `issued`; reconciliation under the same payment identity; no second charge |
| Invoice unpaid at the due date | Hold expired, invoice `void`, both sides told |
| Paid work cannot proceed (conflict, withdrawn authority, suspension, platform failure) | Work stopped, reason code shown, refund recorded under the quote's terms |
| Work grows beyond the quoted scope | Work stops at the quoted scope; a new quote is needed |
## Testing Strategy
Nothing is tested today because nothing exists.
- **Properties.** Properties 1 to 11 as Hypothesis tests against a real database, with generated revisions, retries, competing requests and authority changes.
- **State machines.** A table-driven test of every quote and invoice transition, including every refused one.
- **Money.** Integer arithmetic only; a test that no float reaches an amount.
- **Privacy.** A test that seeds marker values in a matter and finds none in an invoice, a notification, a log, a URL or a provider payload.
- **Gates.** A test per gate that a paid invoice changes no decision.
- **Provider.** Contract tests against the chosen provider's test mode, with its published test values, in a development environment only. No real payment is made in an automated test.
- **No mock in production.** Manual confirmation is a real payment step and is labelled as such; no canned "paid" path exists.
## Current state and gaps
Status values: **Built**, **Partial**, **Not built**, **Blocked**. Evidence is the repository at HEAD `8baa52e`.

| Req | Status | Evidence | Gap and owning task |
|---|---|---|---|
| 1.1 to 1.6 | Not built | No quote code. `FreeformBuilder.tsx` lists payments among actions that cannot be enabled; that stays | Tasks 1.1, 2.1, 10.1 |
| 2.1 to 2.8 | Not built | No quote model or draft | Tasks 1.1, 2.1, 2.2 |
| 3.1 to 3.8 | Not built | The review inbox exists for replies only | Tasks 3.1, 3.2 |
| 4.1 to 4.9 | Not built | `turnContent.ts` and `DisclosurePreview.tsx` say "No payment authority" for sharing consents; no acceptance exists | Tasks 4.1 to 4.3 |
| 5.1 to 5.7 | Not built | No invoice | Tasks 5.1, 5.2 |
| 6.1 to 6.9 | Not built | No payment record or step | Tasks 6.1, 6.2; provider in 11.1 to 11.3 |
| 7.1 to 7.7 | Not built | No billing hold. The screening hold is a separate, partly built mechanism | Tasks 7.1, 7.2 |
| 8.1 to 8.5 | Not built | No link from a delivery to a quote | Tasks 5.2, 8.1, 9.1 |
| 9.1 to 9.8 | Not built | No refund or dispute record | Tasks 8.2, 8.3 |
| 10.1 to 10.5 | Not built | Nothing | Task 7.3 |
| 11.1 to 11.6 | Not built | `legal-agents` is drafted and not built | Task 2.2; `legal-agents` task 5.4 |
| 12.1 to 12.6 | Not built | No billing record exists to protect | Tasks 5.1, 9.4, 12.2 |
| 13.1 to 13.5 | Not built | No wording approved (Open question 8) | Tasks 4.1, 4.2 |
| 14.1 to 14.5 | Not built | No billing event kind; the notification record itself is `operations` task 17 | Tasks 9.2, 9.3 |
| 15.1 to 15.5 | Not built | No billing permission | Task 1.2 |
| 16.1 to 16.6 | Not built | No capability entry. `model_budget` and `budget_policy` describe cost ceilings as "not an invoice" | Tasks 10.1, 10.2 |
| 17.1 to 17.5 | Not built | Nothing | Tasks 1.1, 5.1 |
| 18.1 to 18.6 | Not built | Nothing | Tasks 1.1, 12.1 |
### What must exist first
- The review inbox with exact approval (built for replies) and the permission model (`identity-and-organisations`).
- In-app notifications (`operations` task 17) for anything that needs a person to act.
- The outbox dispatcher (`durable-runtime` task 3) before Provider payment.
- An owner decision on the payment step and, before any real client is charged, professional counsel's review (Open questions 1, 3 and 8).
## Differences from the old spec
1. **New.** The old spec had one line: old task 11.5, "billing or payments only after business-model and professional review", held as deferred. This spec states the behaviour.
2. **A decided model.** The owner chose fixed quotes, payment before work, and a lawyer's approval with the client's acceptance (D51). The old product document only offered a hypothesis that professionals pay for agent capacity.
3. **"No payment authority" is kept and narrowed in meaning.** It stays true of every mandate and sharing consent. Quote acceptance is the one new place a client agrees to a charge.
4. **Agents still cannot move money.** The builder's prohibition is unchanged; billing adds no policy action that lets an agent pay or collect.
5. **Not scheduled.** No P0 task or milestone M0 to M7 depends on this spec.
