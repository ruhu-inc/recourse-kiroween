# Requirements Document
## Introduction
This feature covers how a professional bills a client for work, through the professional's agent. The agent prepares a fixed quote for a named piece of work, a lawyer approves it, the client accepts the exact amount, an invoice is issued, and the work starts once the invoice is paid.

Nothing in this spec is built. The product today has no quote, invoice or payment code, and it states the opposite in three places: every client consent says "no payment authority", the agent builder refuses to enable payments, and the model-usage budgets are internal cost ceilings and not invoices. This spec changes the first deliberately, keeps the second, and leaves the third as it is.

The spec is drafted from the owner's direction of 2026-11-14 (D51). The owner chose:
- professional agents bill clients for their work;
- a fixed quote before the work starts;
- payment before the work starts;
- a lawyer approves each quote and the client accepts the exact amount.

The owner expressed no preference on how the money moves. This spec therefore treats payment as one replaceable step and records the choice as Open question 1, with a recommended first step that needs no payment provider.

The feature has six parts:
1. **Quote.** The professional agent drafts a fixed quote for named work. It can be built from an estimate of legal-agent work.
2. **Approval.** A lawyer approves the exact quote before it is sent. Silence never approves.
3. **Acceptance.** The client sees the exact amount, what it covers and who is paid, and accepts or declines. Acceptance is a consent of its own.
4. **Invoice and payment.** Acceptance issues an invoice. Payment is recorded by a person or, later, by a payment provider.
5. **Work.** Work the quote covers is held until the invoice is paid. Payment buys the work and bypasses no gate.
6. **After.** Cancellation, refunds, changes of scope, records and disputes.

The users are:
- The **client**, who accepts and pays.
- The **professional**: a lawyer, or an authorised member of a firm, who approves quotes and is paid.
- The **professional agent**, which drafts quotes and reports their state, and never takes or makes a payment.
- The **operator**, who can switch the capability off and has no default access to content.

This feature hands off to other specs. It references them and does not specify them:
- `professional-agent-runtime`: the review inbox, exact approval, conversation control and the release gates.
- `professional-agent-builder`: the delegation policy and its prohibition on agent payments.
- `consent-and-agent-network`: mandates, the sharing preview, typed messages and the client's timeline events.
- `screening-and-consultation`: conflict screening, Substantive consent, the Gate and the consultation package.
- `legal-agents`: work orders, work plans and estimates.
- `personal-agent`: the client's timeline and the words shown to the client.
- `identity-and-organisations`: permissions and the safe display of names.
- `durable-runtime`: tasks, holds, the guarded step ledger and the outbox dispatcher.
- `operations`: in-app notifications, retention classes, the capability report and the operator action record.
- `usage-budgets`: model-call accounting. Its cost ceilings are never a price.
- `roadmap`: when this is built and the gates before any real payment.

Requirements describe the behaviour the platform must have. `design.md`, section "Current state and gaps", records that none of it exists yet.
## Glossary
- **Recourse_Platform**: The Recourse backend API, its workers and the client web app, taken together as one system.
- **Quote**: A fixed price for a named piece of work, offered by a professional to one client on one matter, with a currency and an expiry.
- **Quoted work**: The work a quote names: its description, what is included and what is excluded.
- **Quote hash**: The SHA-256 over the canonical form of a quote revision's bound fields.
- **Approver**: A professional authorised to approve a quote for the firm.
- **Acceptance**: The client's recorded consent to one exact quote revision.
- **Invoice**: The immutable record issued when a quote is accepted: payer, payee, amount, currency, tax lines, the quote it comes from and a number.
- **Payee**: The lawyer or firm that is paid.
- **Payment record**: The record that an invoice was paid: who recorded it, when, how, and a reference.
- **Payment step**: The replaceable part of the flow that turns an issued invoice into a paid one.
- **Manual confirmation**: A payment step in which an authorised professional records that payment was received outside the platform.
- **Provider payment**: A payment step in which a payment provider collects the money and reports the result.
- **Refund record**: The record that some or all of a paid invoice was returned.
- **Hold**: The state of quoted work that waits for payment.
## Requirements
### Requirement 1: Who bills whom
**User Story:** As a client, I want to know exactly who is charging me and for what, so that a bill is never a surprise and never comes from a machine acting alone.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL let a verified, published and unsuspended professional bill a client for work on one of that client's matters, through that professional's agent.
2. THE Recourse_Platform SHALL name the Payee on every quote, invoice and receipt as the lawyer or firm, with the safe display name and handle, and SHALL NOT name an agent or the platform as the party charging.
3. THE Recourse_Platform SHALL NOT let a personal agent, a legal agent or an unverified, unpublished or suspended professional agent create a quote.
4. THE Recourse_Platform SHALL NOT let any agent take a payment, make a payment, record a payment as received, approve a quote or accept one.
5. THE Recourse_Platform SHALL keep billing off for a professional until that professional turns it on for their agent, and SHALL keep the whole capability off in a deployment until Requirement 16 allows it.
6. THE Recourse_Platform SHALL NOT let payment, or the offer of payment, change a lawyer's ranking, a match result or the order of a list.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 2: Preparing a quote
**User Story:** As a professional, I want my agent to draft a fixed quote for a named piece of work, so that I can review it and the client can see the price before anything starts.
#### Acceptance Criteria
1. WHEN a professional agent prepares a quote, THE Recourse_Platform SHALL record the matter, the client, the Payee, the Quoted work with what is included and excluded, one fixed total amount, the currency, any tax lines, the terms, and an expiry.
2. THE Recourse_Platform SHALL give each quote a revision number and a Quote hash over those bound fields, and SHALL treat any change to a bound field as a new revision with a new hash.
3. THE Recourse_Platform SHALL require the amount to be a fixed total in one currency. A quote SHALL NOT be open-ended, hourly without a cap, or dependent on a later measurement.
4. THE Recourse_Platform SHALL keep a draft quote private to the firm until it is approved and sent.
5. WHERE the Quoted work includes legal-agent work, THE Recourse_Platform SHALL let the quote reference the work plan and its estimate from `legal-agents`, and SHALL keep the firm's internal cost estimate out of everything the client sees.
6. THE Recourse_Platform SHALL NOT let instruction text, a document or a client message set or change a quote's amount, Payee, currency or scope. Those fields SHALL come only from the professional's draft and the approver's decision.
7. THE Recourse_Platform SHALL let a professional write or edit a quote directly, and SHALL record whether the agent or a person drafted each revision.
8. THE Recourse_Platform SHALL describe the Quoted work in plain words and SHALL NOT promise an outcome, a deadline the professional has not confirmed, or representation beyond the Quoted work.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 3: A lawyer approves each quote
**User Story:** As a lawyer, I want to approve the exact quote before my client sees it, so that my agent never names a price on its own.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL send no quote to a client until an Approver has approved that exact revision.
2. WHEN an Approver approves, THE Recourse_Platform SHALL bind the approval to the Quote hash and revision, the Approver's identity and the time, and SHALL refuse an approval whose expected revision differs from the current one.
3. THE Recourse_Platform SHALL show the Approver the whole quote as the client will see it, beside the firm's internal estimate where one exists.
4. THE Recourse_Platform SHALL accept an approval only from a person who holds the permission to approve quotes for that firm at the time of approval, and SHALL respond 404 to anyone else without revealing that the quote exists.
5. THE Recourse_Platform SHALL NOT treat silence, a timeout, a missed deadline or an agent's action as an approval.
6. WHEN an approved quote is changed, THE Recourse_Platform SHALL void the approval and require a fresh one for the new revision.
7. THE Recourse_Platform SHALL keep quote approval separate from every other grant. Approving a quote SHALL NOT approve a reply, a work order, a consultation package or a release, and no other approval SHALL stand in for it.
8. THE Recourse_Platform SHALL let the Approver reject a draft with a reason, and SHALL keep the rejected revision for the firm's record.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 4: The client accepts the exact amount
**User Story:** As a client, I want to see the exact amount and what it buys before I agree, and to be able to say no, so that I never owe money I did not agree to.
#### Acceptance Criteria
1. WHEN an approved quote is sent, THE Recourse_Platform SHALL show the client the Payee, the Quoted work with inclusions and exclusions, the total amount and currency, the tax lines, the terms, how and when payment is due, what happens if the work is not delivered, and the expiry.
2. WHEN the client accepts, THE Recourse_Platform SHALL create one Acceptance bound to the Quote hash and revision, the client, the matter and the time, and SHALL refuse an acceptance whose hash differs from the current approved revision.
3. THE Recourse_Platform SHALL treat Acceptance as a consent of its own. A mandate, a sharing preview, a Screening consent, a Substantive consent, a Direct-chat grant, a consultation package approval or any other approval SHALL NOT be read as acceptance of a quote, and Acceptance SHALL NOT be read as any of them.
4. THE Recourse_Platform SHALL let the client decline a quote or let it expire at no cost, and SHALL record which happened.
5. THE Recourse_Platform SHALL NOT accept a quote on the client's behalf. A personal agent MAY present a quote and explain it and SHALL NOT accept it.
6. WHEN a quote has expired, been withdrawn, been superseded by a new revision or lost its approval, THE Recourse_Platform SHALL refuse acceptance and SHALL say plainly that the quote is no longer open.
7. THE Recourse_Platform SHALL make repeated acceptance of the same revision idempotent: one Acceptance and one invoice.
8. THE Recourse_Platform SHALL keep "No payment authority" true of every mandate and sharing consent. Acceptance of a quote SHALL be the only place where a client agrees to a charge.
9. THE Recourse_Platform SHALL NOT use urgency, default selection, pre-ticked agreement or wording that implies the client has already agreed.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 5: The invoice
**User Story:** As a client or a professional, I want one clear, unchangeable invoice for each accepted quote, so that both of us hold the same record.
#### Acceptance Criteria
1. WHEN a quote is accepted, THE Recourse_Platform SHALL issue exactly one invoice in the same transaction as the Acceptance.
2. THE Recourse_Platform SHALL record on the invoice the payer, the Payee, the amount, the currency, the tax lines, the Quoted work, the quote revision and hash, the issue date, the due date and an invoice number that is unique for the Payee.
3. THE Recourse_Platform SHALL keep an issued invoice immutable. A correction SHALL void the invoice with a reason and issue a new one, and SHALL NOT edit the original.
4. THE Recourse_Platform SHALL give an invoice exactly one of these states: `issued`, `paid`, `void`, `partly_refunded` or `refunded`, and SHALL record every change of state as an append-only event with the actor and the time.
5. THE Recourse_Platform SHALL show the invoice to the client who owes it and to the Payee's authorised members only, and SHALL respond 404 to anyone else.
6. THE Recourse_Platform SHALL let both sides download the invoice and, once paid, a receipt.
7. THE Recourse_Platform SHALL NOT state on an invoice that a platform fee, a tax registration or a legal status applies unless the recorded facts support it.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 6: Recording payment
**User Story:** As a professional, I want payment recorded truthfully, and as a client I want proof that I paid, so that work starts on a real payment and never on a claim of one.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL move an invoice to `paid` only through the Payment step configured for that Payee, and SHALL record a Payment record with the method, the amount, the currency, the time, who recorded it and a reference.
2. WHERE the Payment step is Manual confirmation, THE Recourse_Platform SHALL accept the confirmation only from an authorised member of the Payee who holds the billing permission, SHALL require the amount received and a payment reference, and SHALL NOT accept it from an agent, from the client or from an operator.
3. WHERE the Payment step is Manual confirmation, THE Recourse_Platform SHALL tell the client how to pay the Payee directly, SHALL state that the platform does not handle the money, and SHALL show the client when the professional has confirmed receipt.
4. WHERE the Payment step is Provider payment, THE Recourse_Platform SHALL mark the invoice paid only on a verified result from the provider for the exact invoice and amount, under one stable payment identity, and SHALL reconcile an uncertain result and SHALL NOT charge again blindly.
5. THE Recourse_Platform SHALL NOT store card numbers, bank credentials or other payment credentials.
6. IF the amount recorded differs from the invoice amount, THEN THE Recourse_Platform SHALL NOT mark the invoice paid and SHALL show both sides the difference.
7. THE Recourse_Platform SHALL make a repeated payment report for the same invoice idempotent, and SHALL create one Payment record.
8. THE Recourse_Platform SHALL treat the Payment step as replaceable: changing it SHALL change how `paid` is reached and SHALL change no other rule in this spec.
9. THE Recourse_Platform SHALL let the client see, for every invoice, whether it is unpaid, paid or refunded, and who recorded that.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 7: Work starts when the invoice is paid
**User Story:** As a professional, I want quoted work to wait until it is paid for, and as a client I want to be told plainly that it is waiting, so that neither of us is misled about what has started.
#### Acceptance Criteria
1. WHILE an accepted quote's invoice is not `paid`, THE Recourse_Platform SHALL hold the work the quote covers: no work order for it is dispatched and no model call is made for it.
2. WHEN the invoice becomes `paid`, THE Recourse_Platform SHALL release the Hold under the original stable identity, after revalidating the quote, the Acceptance, the task state, cancellation and every authority the work needs.
3. THE Recourse_Platform SHALL NOT treat payment as authority. A paid invoice SHALL NOT open the screening Gate, satisfy Substantive consent, approve a work order, pass a release gate, replace an exact-response review or widen any scope.
4. WHILE work is held for payment, THE Recourse_Platform SHALL tell the client that the work has not started and what is needed for it to start, and SHALL NOT describe the work as under way, booked or engaged.
5. WHEN a held quote's invoice is not paid by its due date, THE Recourse_Platform SHALL expire the Hold, start nothing, mark the invoice `void` with the reason and tell both sides.
6. THE Recourse_Platform SHALL NOT withhold or delay, for payment reasons, a safety notice, a decline, a conflict result or a record the client is entitled to.
7. THE Recourse_Platform SHALL keep free every interaction that is not Quoted work: discovery, the sharing preview, conflict screening, service information and the quote itself.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 8: Delivery and receipt
**User Story:** As a client, I want a record of what I paid for and what was delivered, so that I can see the two match.
#### Acceptance Criteria
1. WHEN Quoted work is delivered, THE Recourse_Platform SHALL link the delivered reply or package to the quote and the invoice.
2. THE Recourse_Platform SHALL show the client, on the matter, the quote, the invoice, the payment and the delivery as one record with their dates.
3. THE Recourse_Platform SHALL state delivery truthfully: `delivered` only after the delivery receipt exists, and `partly delivered` when part of the Quoted work is outstanding.
4. THE Recourse_Platform SHALL issue a receipt for a paid invoice that names the Payee, the amount, the date, the method and the reference, and no payment credential.
5. THE Recourse_Platform SHALL NOT mark Quoted work as delivered on a legal agent's or a professional agent's assertion alone. Delivery SHALL follow the existing delivery and review rules.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 9: Cancellation, refunds and work that is not delivered
**User Story:** As a client, I want to know what happens to my money if the work is cancelled or not delivered, and to see any refund recorded.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL state the cancellation and refund terms on the quote, in plain words, before the client accepts.
2. WHEN a client cancels after payment and before the work has started, THE Recourse_Platform SHALL stop the work, record the cancellation and record the refund that the terms require.
3. WHEN paid work cannot be delivered because of a conflict result, a withdrawn or expired authority, a suspended agent or a platform failure, THE Recourse_Platform SHALL stop the work, tell both sides the reason code and record the refund that the terms require.
4. THE Recourse_Platform SHALL record a refund only through a decision by an authorised member of the Payee, or by a verified provider result, and SHALL NOT let an agent decide or record a refund.
5. THE Recourse_Platform SHALL record each refund as a Refund record with the amount, the reason, the actor, the time and a reference, and SHALL move the invoice to `partly_refunded` or `refunded`.
6. THE Recourse_Platform SHALL NOT describe a refund as made until the Refund record exists.
7. WHERE the Payment step is Manual confirmation, THE Recourse_Platform SHALL state that the professional returns the money directly and that the platform records the professional's confirmation only.
8. THE Recourse_Platform SHALL let a client raise a billing dispute on an invoice, SHALL record it with the client's reason, SHALL notify the Payee, and SHALL NOT decide it.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 10: Changes to the work
**User Story:** As a client, I want the price I accepted to stay the price, and to be asked again if more work is needed.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL NOT charge more than the accepted amount for the Quoted work.
2. WHEN the work a matter needs grows beyond the Quoted work, THE Recourse_Platform SHALL stop at the quoted scope, tell both sides, and require a new quote that is approved and accepted under Requirements 3 and 4 before any further paid work starts.
3. THE Recourse_Platform SHALL NOT change an accepted quote. A change SHALL be a new quote that names the quote it follows.
4. WHEN the professional delivers less than the Quoted work, THE Recourse_Platform SHALL record what was not delivered and SHALL apply Requirement 9.
5. THE Recourse_Platform SHALL keep the firm's internal cost separate from the price: spending less or more than the estimate SHALL NOT change what the client owes.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 11: Quotes that cover legal-agent work
**User Story:** As a professional, I want a quote to cover the work my legal agents will do, so that the client pays one fixed price to me and not for each internal step.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL let a quote name a work plan from `legal-agents` as the work it covers, and SHALL record the plan revision the quote was based on.
2. THE Recourse_Platform SHALL price the client-facing work as one fixed total, and SHALL NOT show the client a per-work-order, per-agent or per-model-call charge.
3. WHEN the invoice is paid, THE Recourse_Platform SHALL release the work orders of the covered plan through `legal-agents` Requirement 14.4, each still subject to its own rule, authority decision and budget.
4. THE Recourse_Platform SHALL keep the firm's reserved budget for the plan independent of the client's payment. A paid invoice SHALL NOT raise a work order's budget, and a budget shortfall SHALL NOT raise the client's price.
5. WHEN a covered work plan changes in a way that changes the Quoted work, THE Recourse_Platform SHALL apply Requirement 10.2.
6. THE Recourse_Platform SHALL state on the quote, where legal agents will do part of the work, that the named professional uses AI legal agents and reviews what the client receives, in the words `legal-agents` Requirement 3.7 uses.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 12: Privacy of billing records
**User Story:** As a client, I want my bills to say what I paid for without exposing my matter, so that a payment record never leaks my private facts.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep a quote, an invoice, a Payment record and a Refund record visible only to the client they concern and the Payee's authorised members.
2. THE Recourse_Platform SHALL NOT put a matter narrative, a fact value, a party name other than the payer and Payee, a document name or a quotation into an invoice line, a payment reference, a provider's metadata, a notification, a log or a URL.
3. THE Recourse_Platform SHALL send a payment provider only what the payment needs: the amount, the currency, an opaque invoice reference and the payer's and Payee's payment identities.
4. THE Recourse_Platform SHALL give an operator no default access to quote or invoice content, and SHALL record any support-purpose access as `professional-presence` and `operations` require.
5. THE Recourse_Platform SHALL keep billing records under the retention class `operations` Requirement 29 assigns, including any period the law requires, and SHALL tell the client that such a record is retained.
6. THE Recourse_Platform SHALL NOT use billing records to train a model, to rank a professional or to profile a client.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 13: What a quote is and is not
**User Story:** As a client, I want to understand what agreeing to a quote commits each side to, so that I do not mistake it for something wider.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL describe an accepted quote as an agreement between the client and the named professional for the Quoted work only.
2. THE Recourse_Platform SHALL NOT describe an accepted or paid quote as wider representation, as an ongoing engagement, or as advice already given, and SHALL NOT use "engaged", "retained" or "booked" for it unless the professional's own terms say so and are shown.
3. THE Recourse_Platform SHALL state that the platform is not a party to the agreement for the Quoted work and does not give legal advice.
4. THE Recourse_Platform SHALL show the professional's own terms for the work where the professional supplies them, and SHALL bind the terms' version into the Quote hash.
5. THE Recourse_Platform SHALL NOT let a quote, an invoice or a payment alter the outcome of conflict screening or the client's right to withdraw consent.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 14: Events and notices
**User Story:** As a client or a professional, I want to be told when a quote, an invoice or a payment changes, without the notice itself revealing anything private.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL write one timeline event on the client's matter for each of: quote received, quote accepted, quote declined, quote expired, invoice issued, payment recorded, work started, refund recorded and dispute raised.
2. THE Recourse_Platform SHALL write each event in the same transaction as the change it reports, and SHALL write none when the change rolls back.
3. THE Recourse_Platform SHALL raise an in-app notification through `operations` Requirement 35 for each change that needs a person to act: a quote waiting for approval, a quote waiting for the client, a payment waiting for confirmation and a dispute. A notification SHALL carry no amount, no Payee name and no description of the work.
4. THE Recourse_Platform SHALL show the client every billing state in fixed plain words owned by `personal-agent`, from a stable reason code.
5. THE Recourse_Platform SHALL NOT send a payment reminder more often than the configured maximum, and SHALL stop reminders when the quote expires, is declined or is withdrawn.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 15: Permissions
**User Story:** As a firm owner, I want to decide who may approve quotes and confirm payments, so that money decisions are made only by the people I name.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL require a permission to approve a quote and a permission to confirm a payment or a refund, granted per member by the firm as `identity-and-organisations` defines.
2. THE Recourse_Platform SHALL check the permission against live state at the moment of each approval, confirmation and refund, and SHALL refuse when it is no longer held.
3. THE Recourse_Platform SHALL let an individual lawyer who owns their own agent hold both permissions for that agent.
4. THE Recourse_Platform SHALL NOT let the same action serve two purposes: an approval of a quote SHALL NOT confirm a payment, and a payment confirmation SHALL NOT approve a refund.
5. THE Recourse_Platform SHALL attribute every billing act to a stable internal person id and SHALL show only a safe display name to the other side.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 16: Turning billing on
**User Story:** As the owner, I want billing to stay off until the legal and operating questions are answered, so that no real client is charged by accident.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep billing disabled by default in every environment, and SHALL refuse every quote, acceptance and payment route with a typed unavailable response while it is disabled.
2. THE Recourse_Platform SHALL report `billing.quotes` and `billing.payments` in the capability report as `not_built`, `disabled`, `blocked` or `available`, and SHALL NOT report `available` from a setting alone.
3. THE Recourse_Platform SHALL enable billing in a deployed environment only after a recorded owner decision that names the launch country, the Payment step, the terms shown to clients and the review by professional counsel of fee, tax and conduct rules.
4. THE Recourse_Platform SHALL keep Provider payment disabled until a provider is chosen, its test and live credentials are held as secrets, and a live check is recorded in the evidence format of `operations` Requirement 24.
5. THE Recourse_Platform SHALL NOT enable billing to obtain a recording or a demonstration.
6. THE Recourse_Platform SHALL keep the agent builder's refusal to let an agent make or take payments. Billing SHALL add no policy action that lets an agent move money.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 17: Currency, tax and the platform's share
**User Story:** As the owner, I want money rules stated plainly and nothing assumed, so that the product never invents a tax or takes a fee it is not allowed to take.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL price each quote in exactly one currency and SHALL NOT convert currencies.
2. THE Recourse_Platform SHALL store amounts as integers in the currency's minor unit and SHALL NOT use floating-point arithmetic for money.
3. THE Recourse_Platform SHALL show tax lines only as the Payee enters or confirms them, and SHALL NOT compute, assume or advise on a tax.
4. THE Recourse_Platform SHALL take no share of a professional's fee and add no platform charge to a client's invoice in the first build.
5. IF the owner later decides that the platform takes a fee, THEN THE Recourse_Platform SHALL show that fee to the party who pays it before they agree, and SHALL NOT introduce it without a recorded decision that follows professional counsel's review of fee-sharing rules in the launch country.

_Traces to old spec: old task 11.5 (new requirements; D51)_
### Requirement 18: Records and integrity
**User Story:** As a professional or a client, I want the billing record to be complete and tamper-evident, so that a dispute can be settled from what was recorded.
#### Acceptance Criteria
1. THE Recourse_Platform SHALL keep every quote revision, approval, rejection, Acceptance, invoice, Payment record, Refund record and dispute as append-only records, and SHALL NOT delete or overwrite one.
2. THE Recourse_Platform SHALL commit each billing change through one transaction that includes its event, so that a failure leaves neither a paid invoice without a Payment record nor an Acceptance without an invoice.
3. THE Recourse_Platform SHALL refuse a billing act made against a stale revision and SHALL name the current revision.
4. THE Recourse_Platform SHALL make every billing route idempotent under a client-supplied operation id.
5. THE Recourse_Platform SHALL return refusals from billing routes as the Problem body of `operations` Requirement 12, with stable codes.
6. THE Recourse_Platform SHALL keep invoice numbers unique per Payee and without gaps caused by a failed transaction.

_Traces to old spec: old task 11.5 (new requirements; D51)_
## Open questions
Each question lists the options and what exists today. Tasks that wait on an answer are marked in `tasks.md`.
1. **How the money moves.** The owner gave no preference on 2026-11-14. Options: (a) invoice only, where the client pays the professional directly and an authorised professional confirms receipt (Manual confirmation); (b) the platform collects through a payment provider and passes all of it to the professional (Provider payment, no fee); (c) the platform collects and keeps a share. Recommended: build (a) first, then (b) once the launch country and provider are chosen, and take (c) only after professional counsel's review. Today: nothing exists. Requirement 6.8 keeps the step replaceable so the choice changes no other rule.
2. **Payment provider and launch country.** Provider payment needs a provider that serves the launch country and its currency. The launch jurisdiction is not chosen (roadmap RM2). Today: no provider is integrated.
3. **Fee-sharing, tax and conduct rules.** Requirements 16.3 and 17.5 need professional counsel's review of whether a platform may collect or share a lawyer's fee, how fees must be described, and what tax applies in the launch country. Today: no review exists.
4. **Refund terms.** Requirement 9 records refunds under the terms on the quote. Options: (a) each professional writes their own terms; (b) the platform offers a default (full refund before work starts, none after delivery, a professional's decision in between) that a professional may replace. Recommended: (b). Today: no terms exist.
5. **Who may approve a quote and confirm a payment.** Requirement 15 names two permissions. Options: (a) two new permissions, `bill_approve` and `bill_confirm`; (b) one `billing` permission for both; (c) reuse `publish` or `review`. Recommended: (a), so a firm can separate the two. Today: none is defined.
6. **When billing is built.** D51 records the owner's direction to draft this spec and to implement billing. Options: (a) after the P0 submission; (b) in parallel with P0. No P0 task depends on it. Today: nothing is scheduled. This is roadmap question RM7.
7. **Whether a price list comes later.** The owner chose a lawyer's approval of each quote. Options: (a) keep that only; (b) later let a firm publish an approved price list from which the agent may quote without a per-quote approval. Today: (a). Option (b) would need a new decision.
8. **What an accepted quote is in law.** Requirement 13 describes it as an agreement for the Quoted work only. Professional counsel must confirm the wording for the launch country, including whether acceptance creates a client relationship under local conduct rules. Today: no wording is approved.
9. **Quotes before conflict screening.** Options: (a) a professional may quote before screening, and paid work that then fails screening is refunded under Requirement 9.3; (b) a quote may be sent only after a Clearance. Recommended: (b) for substantive work, since it avoids taking money for work that cannot proceed. Today: neither is built.
10. **Due date and reminders.** Requirements 7.5 and 14.5 need a default payment period and a reminder maximum. Today: no approved numbers.
11. **Retention period for billing records.** Requirement 12.5 follows `operations` Requirement 29, whose periods are the owner's and counsel's decision. Tax law in the launch country may set a minimum. Today: no class is assigned.
