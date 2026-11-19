# Implementation Plan
## Overview
Nothing in this spec is built, so every requirement has a task. Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".

The work falls in three parts: quotes, approval, acceptance and invoices (groups 1 to 5); payment by a professional's confirmation, the hold on work, delivery and refunds (groups 6 to 9); and enablement and a payment provider (groups 10 and 11). Group 12 holds the tests. The first two parts need no payment provider and no launch-country decision. No real client may be charged until task 10.2 records the owner's decision.

When any of it starts is the owner's decision (Open question 6). No P0 task depends on this spec.
## Tasks
- [ ] 1. Records and permissions
  - [ ] 1.1 Add the billing records and their state machines
    - Add `Quote`, `QuoteRevision`, `QuoteApproval`, `QuoteAcceptance`, `Invoice`, `InvoiceEvent`, `PaymentRecord`, `RefundRecord`, `BillingDispute` and `BillingSettings` with a migration. Store amounts as integers in the currency's minor unit, one currency per quote, and use no float for money. Compute the Quote hash as SHA-256 over the canonical form of a revision's bound fields; any change to a bound field is a new revision.
    - Keep the quote and invoice state machines in one module with a transition table and append-only events with actor and time. Nothing is deleted or overwritten. Number invoices uniquely per Payee, with no gap from a failed transaction. Name the Payee as the lawyer or firm, never an agent or the platform.
    - Every route takes an operation id and is idempotent; a stale revision is refused with the current one named; refusals use the Problem body with stable codes.
    - _Requirements: 1.2, 2.2, 2.3, 5.4, 17.1, 17.2, 18.1, 18.2, 18.3, 18.4, 18.5, 18.6_
    - _Old task: 11.5_
  - [ ] 1.2 Add the billing permissions (blocked: open question 5)
    - Add the permission to approve a quote and the permission to confirm a payment or a refund, granted per member in `identity-and-organisations`. An individual lawyer who owns their agent holds both. Check each against live state at the moment of the act. One act never serves two purposes. Attribute every act to a stable internal person id and show the other side a safe display name only.
    - _Requirements: 15.1, 15.2, 15.3, 15.4, 15.5_
    - _Old task: 11.5_
- [ ] 2. Quotes
  - [ ] 2.1 Draft and revise a quote
    - Depends on 1.1.
    - Add `POST /v1/quotes` and `GET /v1/quotes/{id}`. A verified, published, unsuspended professional agent, or a member of the Payee with matter access, drafts a quote: the matter, the client, the Payee, the quoted work with inclusions and exclusions, one fixed total, the currency, tax lines, terms and an expiry. Refuse a personal agent, a legal agent and an ineligible professional agent. Record whether the agent or a person drafted each revision.
    - A draft is private to the firm. The amount, Payee, currency and scope come only from the draft's typed fields; no instruction, document or client message sets or changes them. Describe the work in plain words, promising no outcome, no unconfirmed deadline and nothing beyond the quoted work.
    - _Requirements: 1.1, 1.3, 2.1, 2.4, 2.6, 2.7, 2.8_
    - _Old task: 11.5_
  - [ ] 2.2 Build a quote from a work plan
    - Depends on 2.1.
    - Let a quote name a `legal-agents` work plan revision as the work it covers and read that plan's estimate. Store the firm's internal estimate apart from the price and show it to no client. Price the client-facing work as one fixed total, with no per-work-order, per-agent or per-model-call charge. Where legal agents do part of the work, say so on the quote in the words of `legal-agents` Requirement 3.7. A plan change that changes the quoted work needs a new quote.
    - Needs `legal-agents` task 5.4.
    - _Requirements: 2.5, 11.1, 11.2, 11.5, 11.6_
    - _Old task: 11.5_
- [ ] 3. A lawyer's approval
  - [ ] 3.1 Approve or reject the exact quote
    - Depends on 1.2 and 2.1.
    - Add `POST /v1/quotes/{id}/approve`, `/reject` and `/withdraw`. Send nothing to a client until a person holding the approval permission approves that exact revision. Bind the approval to the Quote hash and revision, the approver and the time, and refuse an approval whose expected revision is stale. Answer 404 to anyone without the permission. Silence, a timeout or an agent's act never approves. A changed quote voids its approval. Keep a rejected revision with its reason.
    - Quote approval is its own grant: it approves no reply, work order, package or release, and nothing else stands in for it.
    - _Requirements: 1.4, 3.1, 3.2, 3.4, 3.5, 3.6, 3.7, 3.8_
    - _Old task: 11.5_
  - [ ] 3.2 Show quotes in the review inbox
    - Depends on 3.1.
    - Add quotes to the practice console's inbox. Show the whole quote as the client will see it, beside the firm's internal estimate where one exists.
    - _Requirements: 3.3_
    - _Old task: 11.5_
- [ ] 4. The client's acceptance
  - [ ] 4.1 Build the client's quote view (blocked: open question 8)
    - Depends on 3.1.
    - Show the Payee by safe name and handle, the quoted work with inclusions and exclusions, the total and currency, the tax lines, the terms, how and when payment is due, the cancellation and refund terms, what happens if the work is not delivered, and the expiry. Offer Accept and Decline with no default, no pre-ticked agreement and no urgency.
    - Describe an accepted quote as an agreement between the client and the named professional for the quoted work only. Say that the platform is not a party and gives no legal advice. Do not use "engaged", "retained" or "booked" unless the professional's own terms, which are shown and bound into the hash, say so. The exact wording waits on professional counsel (Open question 8).
    - _Requirements: 4.1, 4.9, 9.1, 13.1, 13.2, 13.3, 13.4_
    - _Old task: 11.5_
  - [ ] 4.2 Accept or decline the exact revision
    - Depends on 3.1.
    - Add `POST /v1/quotes/{id}/accept` and `/decline` for the client who owns the matter. Create one `QuoteAcceptance` bound to the Quote hash and revision, the client, the matter and the time. Refuse a hash that is not the current approved, sent, unexpired revision and say plainly that the quote is no longer open. Repeating an acceptance gives the same acceptance and the same invoice. Declining or expiry costs nothing and is recorded.
    - No agent accepts on the client's behalf; a personal agent may present and explain a quote only. A quote, an invoice or a payment changes no screening result and no right to withdraw consent.
    - _Requirements: 4.2, 4.4, 4.5, 4.6, 4.7, 13.5_
    - _Old task: 11.5_
  - [ ] 4.3 Keep the consents apart
    - Depends on 4.2.
    - Test that a mandate, a sharing preview, a Screening consent, a Substantive consent, a Direct-chat grant and a package approval never create an invoice, and that a quote acceptance satisfies none of them. Keep "No payment authority" on every mandate and sharing consent; quote acceptance is the only place a client agrees to a charge.
    - _Requirements: 4.3, 4.8_
    - _Old task: 11.5_
- [ ] 5. The invoice
  - [ ] 5.1 Issue the invoice with the acceptance
    - Depends on 4.2.
    - In the transaction that records the acceptance, issue exactly one invoice: payer, Payee, amount, currency, tax lines, quoted work, quote revision and hash, issue date, due date and number. An issued invoice is never edited; a correction voids it with a reason and issues a new one. Show it only to the payer and the Payee's authorised members and answer 404 to anyone else.
    - Show tax lines only as the Payee entered or confirmed them; compute and assume no tax. Add no platform fee. Put no matter narrative, fact value, third-party name, document name or quotation into an invoice line. State no fee, tax registration or legal status the recorded facts do not support.
    - _Requirements: 5.1, 5.2, 5.3, 5.5, 5.7, 12.1, 12.2, 17.3, 17.4_
    - _Old task: 11.5_
  - [ ] 5.2 Produce the invoice document and the receipt
    - Depends on 5.1.
    - Let both sides download the invoice and, once paid, a receipt naming the Payee, the amount, the date, the method and the reference, with no payment credential.
    - _Requirements: 5.6, 8.4_
    - _Old task: 11.5_
- [ ] 6. Payment by a professional's confirmation
  - [ ] 6.1 Add the payment step and manual confirmation
    - Depends on 1.2 and 5.1.
    - Define the payment step as an interface that reports a verified `paid` result with a `PaymentRecord`, or a refund with a `RefundRecord`. Changing the step changes how `paid` is reached and no other rule.
    - Build manual confirmation: `POST /v1/invoices/{id}/confirm-payment` accepts the amount received and a payment reference only from a member of the Payee holding the payment permission, never from an agent, the client or an operator. An amount that differs from the invoice leaves it `issued` and shows both sides the difference. A repeated report creates one record. Tell the client how to pay the professional directly and that the platform does not handle the money. Store no card number, bank credential or other payment credential.
    - _Requirements: 6.1, 6.2, 6.3, 6.5, 6.6, 6.7, 6.8, 9.7_
    - _Old task: 11.5_
  - [ ] 6.2 Show the payment state to both sides
    - Depends on 6.1.
    - For every invoice, show whether it is unpaid, paid or refunded, and who recorded that, with the time the professional confirmed receipt.
    - _Requirements: 6.9_
    - _Old task: 11.5_
- [ ] 7. Holding and releasing the work
  - [ ] 7.1 Hold quoted work until the invoice is paid
    - Depends on 6.1.
    - While an accepted quote's invoice is not `paid`, dispatch no work order for the quoted work and make no model call for it. Tell the client the work has not started and what it needs to start; never call it under way, booked or engaged. At the due date, expire the hold, start nothing, void the invoice with the reason and tell both sides.
    - Keep free everything that is not quoted work: discovery, the sharing preview, conflict screening, service information and the quote itself. Never withhold a safety notice, a decline, a conflict result or a record the client is entitled to for payment reasons.
    - _Requirements: 7.1, 7.4, 7.5, 7.6, 7.7_
    - _Old task: 11.5_
  - [ ] 7.2 Release on payment, and grant nothing else
    - Depends on 7.1.
    - When the invoice becomes `paid`, release the hold once, under the original stable identity, after revalidating the quote, the acceptance, the task state, cancellation and every authority the work needs. For a covered work plan, release its work orders through `legal-agents`, each still under its own rule, authority decision and budget; a paid invoice raises no work order's budget and a budget shortfall raises no price.
    - Make no gate read billing state: a paid invoice opens no screening Gate, satisfies no consent, approves no work order, passes no release gate and replaces no review.
    - _Requirements: 7.2, 7.3, 11.3, 11.4_
    - _Old task: 11.5_
  - [ ] 7.3 Hold the price and stop at the quoted scope
    - Depends on 7.2.
    - Never charge more than the accepted amount for the quoted work, whatever the firm's internal spend. When the work grows beyond the quoted scope, stop there, tell both sides, and start no further paid work without a new quote that is approved and accepted. An accepted quote is never changed; a follow-on quote names the one it follows. Record what was not delivered when less than the quoted work is done.
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5_
    - _Old task: 11.5_
- [ ] 8. Delivery, refunds and disputes
  - [ ] 8.1 Link delivery to the quote
    - Depends on 7.2.
    - Link the delivered reply or package to the quote and the invoice. State `delivered` only after the delivery receipt exists and `partly delivered` when part is outstanding. An agent's assertion alone delivers nothing; delivery follows the existing delivery and review rules.
    - _Requirements: 8.1, 8.3, 8.5_
    - _Old task: 11.5_
  - [ ] 8.2 Record cancellations and refunds (blocked: open question 4)
    - Depends on 6.1.
    - When a client cancels after payment and before the work starts, or paid work cannot be delivered because of a conflict result, a withdrawn or expired authority, a suspended agent or a platform failure, stop the work, show the reason code and record the refund the quote's terms require. Add `POST /v1/invoices/{id}/refunds`: only an authorised member of the Payee, or a verified provider result, records a refund, never an agent. Each refund is a `RefundRecord` and moves the invoice to `partly_refunded` or `refunded`. Say a refund is made only once its record exists.
    - The default refund terms wait on Open question 4.
    - _Requirements: 9.2, 9.3, 9.4, 9.5, 9.6_
    - _Old task: 11.5_
  - [ ] 8.3 Let a client raise a dispute
    - Depends on 5.1.
    - Add `POST /v1/invoices/{id}/disputes`. Record the client's reason and notify the Payee. The platform records the dispute and does not decide it.
    - _Requirements: 9.8_
    - _Old task: 11.5_
- [ ] 9. What both sides see
  - [ ] 9.1 Show the billing record on the matter
    - Depends on 5.1.
    - Show the client, on the matter, the quote, the invoice, the payment and the delivery as one record with their dates.
    - _Requirements: 8.2_
    - _Old task: 11.5_
  - [ ] 9.2 Write the timeline events
    - Depends on 5.1.
    - Write one event on the client's matter for each of quote received, accepted, declined and expired, invoice issued, payment recorded, work started, refund recorded and dispute raised, in the transaction of the change it reports. Add the kinds to the timeline list and to the client's neutral-update fallback. Show each state in fixed plain words from a stable reason code, using the map `personal-agent` owns.
    - _Requirements: 14.1, 14.2, 14.4_
    - _Old task: 11.5_
  - [ ] 9.3 Notify and remind (blocked: open question 10)
    - Depends on 9.2.
    - Raise an in-app notification through `operations` task 17 for a quote waiting for approval, a quote waiting for the client, a payment waiting for confirmation and a dispute. A notification carries no amount, no Payee name and no description of the work. Send no more reminders than the configured maximum and stop when the quote expires, is declined or is withdrawn. The numbers wait on Open question 10.
    - _Requirements: 14.3, 14.5_
    - _Old task: 11.5_
  - [ ] 9.4 Apply retention and forbid secondary use (blocked: open question 11)
    - Depends on 5.1.
    - Keep billing records under the retention class `operations` Requirement 29 assigns and tell the client a record is retained. Give an operator no default access to quote or invoice content and record any support-purpose access. Add a test that no billing record feeds model training, ranking or client profiling.
    - _Requirements: 12.4, 12.5, 12.6_
    - _Old task: 11.5_
  - [ ] 9.5 Build the firm's billing tab and settings
    - Depends on 6.1.
    - In the practice console, list the firm's quotes, invoices and payments, and let the firm owner turn billing on for an agent, choose the payment step, write the payment instructions and the terms, and set the due period. Billing stays off for a professional until they turn it on.
    - _Requirements: 1.5_
    - _Old task: 11.5_
- [ ] 10. Turning billing on
  - [ ] 10.1 Keep billing off by default and report it truthfully
    - Mount every billing route behind a capability state that is off by default in every environment, returning a typed unavailable response and writing nothing while it is off. Report `billing.quotes` and `billing.payments` in the capability report as `not_built`, `disabled`, `blocked` or `available`, and never `available` from a setting alone. Never enable billing to obtain a recording or a demonstration.
    - Keep the agent builder's refusal to let an agent make or take payments, and add no policy action that moves money. Add a test that neither payment nor a quote changes a ranking, a match or the order of a list.
    - _Requirements: 1.6, 16.1, 16.2, 16.5, 16.6_
    - _Old task: 11.5_
  - [ ] 10.2 Record the decision that enables billing (blocked: open questions 1 and 3)
    - Depends on 10.1.
    - Enable billing in a deployed environment only after a recorded owner decision in `docs/06-research-and-decisions.md` that names the launch country, the payment step, the terms shown to clients and professional counsel's review of fee, tax and conduct rules. A platform fee, if ever taken, needs its own recorded decision after counsel's review of fee-sharing, and is shown to whoever pays it before they agree.
    - _Requirements: 16.3, 17.5_
    - _Old task: 11.5_
- [ ] 11. Payment through a provider (blocked: open questions 1 and 2)
  - [ ] 11.1 Add the provider adapter behind the payment step
    - Depends on 6.1.
    - Add the chosen provider as a second payment step. Send it only the amount, the currency, an opaque invoice reference and the payer's and Payee's payment identities. Collect through the fenced outbox under one stable payment identity per invoice.
    - Needs the dispatcher of `durable-runtime` task 3.
    - _Requirements: 6.4, 12.3_
    - _Old task: 11.5_
  - [ ] 11.2 Verify results and reconcile
    - Depends on 11.1.
    - Add `POST /v1/billing/provider/webhook`, accepted only with the provider's verified signature. Mark an invoice paid only on a verified result for the exact invoice and amount. Reconcile an uncertain result under the same identity and never charge again blindly. A repeated result creates one record.
    - _Requirements: 6.4, 6.7_
    - _Old task: 11.5_
  - [ ] 11.3 Record the live check and enable the provider
    - Depends on 10.2 and 11.2.
    - Hold the provider's credentials as secrets. Run a live check in the provider's test mode and record it in the evidence format of `operations` Requirement 24. Keep provider payment disabled until that record exists.
    - _Requirements: 16.4_
    - _Old task: 11.5_
- [ ] 12. Tests
  - [ ] 12.1 Add the property tests
    - Depends on 7.3 and 8.2.
    - Properties 1 to 9 and 11 from `design.md`, with Hypothesis against a real database: exact approval, exact and single acceptance, consents do not substitute, only people move money, paid means paid, no work before payment, payment is not authority, the price holds, records are append-only and whole, off means off. Add a table-driven test of every quote and invoice transition, including each refused one, and a test that no float reaches an amount.
    - _Requirements: 1.4, 3.1, 4.2, 4.3, 5.3, 6.1, 7.1, 7.3, 10.1, 16.1, 18.1, 18.2_
    - _Old task: 11.5_
  - [ ] 12.2 Test that billing records hold no private content
    - Depends on 9.3.
    - Property 10: seed marker values in a matter's facts, documents and party names, run the whole flow, and find none in an invoice, a payment reference, a notification, a log line or a URL.
    - _Requirements: 12.2, 12.3, 14.3_
    - _Old task: 11.5_
## Notes
- Tasks marked "(blocked: open question N)" wait on an answer in `requirements.md`, section "Open questions".
- Old task 11.5 (the `_Old task:` lines) is the one line the retired `public-platform` spec had for billing and payments.
- Groups 1 to 9 need no payment provider. With manual confirmation the platform records a professional's statement that money was received and handles no money itself; it is a real payment step, not a stand-in.
- No real client may be charged before task 10.2. Until then the capability is off in every deployed environment.
- No task lets an agent approve a quote, accept one, confirm a payment or decide a refund, and none adds a policy action that moves money.
- Provider tests use the provider's test mode and its published test values in a development environment. No automated test makes a real payment.
## Task Dependency Graph
Tasks in a wave can start once every task in earlier waves they depend on is complete. Blocked tasks stay in the graph and still wait on their open question.
```json
{
  "waves": [
    {
      "id": 0,
      "tasks": [
        "1.1",
        "1.2",
        "10.1"
      ]
    },
    {
      "id": 1,
      "tasks": [
        "2.1",
        "10.2"
      ]
    },
    {
      "id": 2,
      "tasks": [
        "2.2",
        "3.1"
      ]
    },
    {
      "id": 3,
      "tasks": [
        "3.2",
        "4.1",
        "4.2"
      ]
    },
    {
      "id": 4,
      "tasks": [
        "4.3",
        "5.1"
      ]
    },
    {
      "id": 5,
      "tasks": [
        "5.2",
        "6.1",
        "8.3",
        "9.1",
        "9.2",
        "9.4"
      ]
    },
    {
      "id": 6,
      "tasks": [
        "6.2",
        "7.1",
        "8.2",
        "9.3",
        "9.5",
        "11.1"
      ]
    },
    {
      "id": 7,
      "tasks": [
        "7.2",
        "11.2",
        "12.2"
      ]
    },
    {
      "id": 8,
      "tasks": [
        "7.3",
        "8.1",
        "11.3"
      ]
    },
    {
      "id": 9,
      "tasks": [
        "12.1"
      ]
    }
  ]
}
```
