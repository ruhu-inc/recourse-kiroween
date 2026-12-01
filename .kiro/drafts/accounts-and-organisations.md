# Accounts, Organisations and Plans

Draft, 2026-12-01, for review. Nothing here is built or scheduled. The Kiroween submission closes on 4 December 2026, so all of this is post-submission work. Proposed as **D56** (D55 is already proposed by the multilingual draft), to be recorded in document 06 when the affected specs change.

Revised the same day after a review against the specs and the code. Each finding of that review was checked before it was taken in.

## 1. Decision

The owner directed on 1 December 2026:

- **Recourse is one product for everyone,** in the way LinkedIn and X are. Individuals, businesses, lawyers and law firms use the same app and the same sign-in.
- **The name stays Recourse** unless it fails the checks in `naming-shortlist.md`. It should cover what Yamalé (yamalelegal.com) offers: legal search, documents, finding a lawyer and firm tools. Government advisory and nonprofit work, if any, belong to Ruhu, not to the product.
- **Everyone signs up the same way.** No account type is chosen at registration. A person adds a professional profile or creates a firm from their own account.
- **Save, not Follow.** A person can save a lawyer's or firm's profile to come back to it. Saved profiles are listed under Profile.
- **No feed and no separate Updates page.** Notifications get filters instead.
- **Verification stays,** and it should say what was checked.
- **No business accounts.** A business owner uses their own account and adds business details. Large businesses that need shared matters and team permissions use Alvary (section 13).

**Alvary serves large organisations** (owner, 2026-12-01: "Alvary has this, and that is the project"). Alvary is a separate Ruhu product with organisations, shared matters, permissions and enterprise features. Recourse doesn't rebuild them. It serves individuals, small businesses, lawyers and firms.

## 2. Where Recourse Is Today

| Area | Today | Source |
|---|---|---|
| Sign-in | Clerk. One `users` row per person. Guest chat can be claimed into an account | `app/models/identity.py` |
| Account role | `account_role` is `personal`, `professional` or null. It chooses the first screen and grants nothing | `identity-and-organisations` Requirement 7 |
| First question | "How will you use Recourse?" with two choices | Requirement 18 |
| Who owns a record | Always the Principal from the token. No owner, user id or role is taken from a body, query or header | Requirements 3.7 and 20 |
| Organisations | `org_type` is `firm` or `legal_aid`. Only `firm` can be created | Requirements 11 and 12 |
| Permissions | A fixed set for firms: `edit`, `publish`, `review`, `intake`, `connect`, `manage_budget`, `manage_team`, `conflict_screen`. Membership alone grants nothing | Requirement 11 |
| Clerk organisations | Never used. They grant nothing, and Clerk never asks a person to create one | D53 |
| Invitations | By email, accepted only by that verified email. The code has `FirmInvitation`; Requirements 13 and 19 still describe adding members by ID | `FirmInvitation` |
| Professional profiles | Created by a person (`LawyerProfile.owner_user_id`). Without a firm, the profile's agent is a `lawyer` agent the person owns. With a firm, it is a `firm` agent the organisation owns | `professional_service.py` |
| Publication | A profile is `draft`, `published`, `paused` or `suspended` | `LawyerProfile` |
| Verification | One record per profile. Whether it is current is computed when read, never by a sweeper. There is no firm-level verification | professional-presence Requirement 7.4 |
| Public pages | Show no verification date. A verified domain appears beside the handle, never as the Verified badge | professional-presence Requirements 36.2 and 37.9 |
| Handles | Professional agents and firms only. Personal accounts, personal agents and legal agents can't obtain one. Changes in 6.2 | professional-presence Requirement 14.12 |
| Matching | Lawyer matches ordered by score, ties broken by display name. There is no live availability | consent-and-agent-network Requirement 2.5; professional-presence Requirement 11.5 |
| Notifications | In-app only, for events that need a person to act. Fixed lists of types and object types, 32-character object IDs, safe status codes, no content | operations Requirement 35; `app/models/notification.py` |
| Matters | Always owned by one person | `Inquiry.owner_user_id` |
| Subscriptions | Proposed for specialist agents | [docs/15](../../docs/15-specialist-agents-and-subscriptions.md) section 5 |
| Languages | English, French, Portuguese, Arabic and Swahili, with Arabic right to left | `.kiro/drafts/multilingual/` |

## 3. Principles

1. **One person, one sign-in.** A person never needs a second login.
2. **The personal space is private.** No firm a person belongs to can see their own chats, matters, memory, saved profiles, business details or plan invoices, whatever permissions it grants.
3. **Firms are made from a person's account.** Never at sign-up, and never through Clerk (D53).
4. **Choices choose screens. Authority comes from permissions and verification.** This is the existing rule in Requirement 7.6.
5. **What a lawyer receives is what the person approved.** Anything about a person or their business reaches a lawyer only as a copy taken from an approved disclosure, never read live from the person's profile.
6. **Build for the customers who exist.** The core rules on who owns a matter and who can see it change only when a real customer needs it.

## 4. Rules for Every Step

- **Languages.** Every new label, badge, filter, notification and error is added to all five catalogues (en, fr, pt, ar, sw). Strings about consent, sharing, verification and payment go through the multilingual draft's review for sensitive text. The API returns stable codes, not English text. Dates use `Intl`. Handles and domains are isolated left to right inside Arabic text.
- **Not found looks the same as not yours.** A business detail or saved profile that doesn't belong to the caller returns 404 (identity-and-organisations Requirement 21).
- **Retention, export and deletion** for every new table come from operations Requirement 29 classes, never from invented periods. Section 15 lists what is needed.
- **Firms pay for their own plan.** Subscriptions carry `owner_user_id` or `owner_organisation_id`, one of the two, using the existing pattern on agents, because a firm is already an organisation.

## 5. Who Uses Recourse

| Audience | How they use Recourse | Build |
|---|---|---|
| Individuals | Their account and personal agent | Exists |
| Small businesses and sole traders | The owner's own account, with business details (section 7) | New, small |
| Lawyers | Their account plus a verified professional profile | Exists |
| Law firms | A `firm` organisation with members and permissions | Exists |
| Large businesses with legal or HR teams | Alvary, not Recourse (section 13) | None |

## 6. Sign-Up, the First Question and Handles

### 6.1 The First Question

Sign-up is the same for everyone. Afterwards, one question:

**What brings you to Recourse?**

| Choice | Opens | `account_role` |
|---|---|---|
| A legal question of my own | The chat | `personal` |
| My business | The chat, with a prompt to add business details | `personal` |
| I'm a lawyer or a firm | The professional profile and licence check, with "Create your firm" offered after | `professional` |

Rules:

- The screen says that the choice only decides what opens first and can be changed later. Requirement 18.4 already says this.
- Skip the question when the person already chose before signing in. The onboarding benchmark (`.kiro/drafts/onboarding-benchmark.md`, item 3) proposes carrying the path through sign-in.
- The business prompt can be dismissed. Dismissing it is saved on the account and is not shown again. The person can add business details later under Profile, or when starting a matter.
- `account_role` keeps its two values. A business owner is `personal`.

### 6.2 Everyone Has a Handle

Owner decision, 2026-12-01: "everyone must have a handle on the product". This reverses docs/14 section 1 and professional-presence Requirement 14.12, which gave handles only to professional agents. The privacy reason they gave still holds: a lasting name must not let a firm recognise the same person across matters. So the rules below keep the handle away from matters.

**Who has one:**

| Who | Handle |
|---|---|
| Every account (individuals, business owners, lawyers, firm staff) | Yes, one per person, names the person |
| Professional agent (lawyer or firm) | Yes, as today, separate from the person's own handle |
| Firm organisation | Yes, as today (the firm's prefix) |
| Personal agent | No. It keeps the private name the person chose |
| Legal agent | No. It is never public |
| Guest | No. A handle is given when the guest chat is claimed into an account |

**Getting one:**
- At sign-up, after the first question, Recourse suggests a handle built from the person's name and shows it with **Keep** and **Change**. The person can't finish onboarding without one. Skipping keeps the suggestion.
- The same format, reserved words, look-alike check and single namespace as agent handles (docs/14 sections 3 to 5, `app/services/handles.py`). A person's handle and an agent's handle can never collide.
- A person can change their handle at most once every 30 days, like a firm handle. An old handle is never given to anyone else.
- Accounts that exist before this ships get a suggested handle and a one-time prompt to keep or change it, as the agent-handle migration did (Requirement 14.13).
- Every reference stores the user ID, never the handle (docs/14 principle 8).

**What a person's handle shows, and to whom:**
- The handle page shows the display name and handle, and for a lawyer, links to the professional profiles they publish. Nothing else in phase 1: no matters, no topics, no saved profiles, no businesses, no activity.
- Only signed-in people can open it. It isn't in search engines or in the lawyer directory. Finding a person needs their exact handle.

**Keeping it off matters (the privacy rule):**
- A lawyer never receives a person's handle through a matter, a screening request, a share package, a consultation brief, a quote or an invoice. On the lawyer's side the person still appears as "Enquirer", or by what they chose to share.
- A person can choose to share their handle on a matter. It is then a field in the disclosure preview like any other, included in the package hash, and blocked by the send guard when not shared (consent-and-agent-network Requirement 15.12).
- Agents never put a person's handle into a message unless it was shared on that matter.

**Deletion:** deleting an account retires its handle. It is never reissued, and the page returns 404.


## 7. Business Details

### 7.1 What It Is

- **Under Profile:** a **Your Businesses** section. A person can add up to 10 businesses:
  - a name of 1 to 200 characters;
  - a country, as an ISO 3166-1 code;
  - optionally, a company registration number of up to 64 characters.

  A business here is a set of details, not an account. It has no members, no permissions and no agent. The entries are shortcuts for filling in a matter.
- **On a matter:** when starting a matter, or later, the person can mark it **This is for a business**. They pick one of their businesses or type the details. The matter keeps **its own copy** of the details. Editing or deleting the entry under Profile never changes a matter.
- The person can change or remove a matter's business details at any time, with the effects in 7.3.
- The matter still belongs to the person, and their personal agent still works on it.

### 7.2 What a Lawyer Receives

When a matter is for a business, the business is the client. A lawyer needs that for the conflict check and the engagement letter.

- **Screening:** only the business name is sent, as a party with role `client`, inside the minimal screening package the person approves (screening-and-consultation Requirement 2.2). The country and registration number are never part of screening.
- **Share packages and consultation briefs:** the business name, country and registration number are fields the person sees in the preview. They are included in the package hash like any other field.
- **The lawyer's view** says "Client: Obi Foods Ltd, as stated by the client". The details are not verified.
- **The send guard** (consent-and-agent-network Requirement 15.12) also blocks a business detail that the person has not shared, in the same way it blocks an unshared fact.

### 7.3 Changing Details After Sharing

- A disclosure keeps the copy the person approved. Changing the matter's business details never changes what was already sent.
- Changing or removing the business details marks every package that included them `needs_reconsent` (consent-and-agent-network Requirement 11). It also starts a fresh screening with any recipient whose screening used the old name (screening-and-consultation Requirement 9).

### 7.4 Invoices

- **Recourse's invoices:** the person can choose one of their businesses for their plan's invoices. Each invoice copies the business's name, country and registration number when it is issued.
- **A lawyer's quote or invoice on a business matter** names the business as the client. The name is taken from the approved disclosure snapshot, never from the matter or the profile. Issued invoices stay immutable (billing Requirement 5.3), and the business is the payer that billing Requirement 12.2 allows.

### 7.5 Limits

- One person owns the matter. If they leave the business, the matter goes with them.
- Colleagues can't see or work on it.
- Recourse has no business organisations (section 13).

### 7.6 Data

- **`business_details`:** owner user, name, country, optional registration number, `created_at`. Deleted with the account.
- **On matters:** the copied `business_name`, `business_country` and `business_registration_number`, all nullable. There is no link to the Profile entry.
- **Export:** the matter's copy is part of the matter export (matters-and-memory Requirement 25). The Profile entries are part of the account export.

## 8. Saved Profiles

### 8.1 What It Is

- **On a professional profile,** for a lawyer or a firm: a **Save** button beside "Talk to Agent". After saving it reads **Saved**, and pressing it again removes the profile.
- **Under Profile:** a **Saved** section listing what the person saved, each entry with its Verified badge and with "Talk to Agent" and "Remove".
- **Only a listed profile can be saved:** published, with current verification and not suspended. Anything else returns 404, as for any profile the caller can't see.
- **A saved entry points at the profile's ID,** never its handle, so a rename doesn't break it.

### 8.2 What Saving Does

1. **"Saved by you" first in lawyer matches.** Among a matter's matches, those the person saved and that have a positive match score appear in a "Saved by you" group above the rest. Each group keeps the order consent-and-agent-network Requirement 2.5 sets: best score first, ties by display name. A saved profile that doesn't match the matter is not shown. This needs an amendment to Requirement 2.5. Payment never changes the order (billing Requirement 1.6).
2. **Notice of changes that affect trust,** through `saved_profile_changed` (9.2). The person is told when a saved profile:
   - no longer has current verification;
   - leaves `published` (paused, suspended or returned to draft);
   - is deleted;
   - for a firm profile, when its organisation is no longer active.

   Whether a profile is current stays computed when read (professional-presence Requirement 7.4). A scheduled job only *detects* these changes to send the notice, at most 24 hours after they happen. "A lawyer left their firm" has no clean event in the model today, so it is not a trigger.

### 8.3 Privacy

- The lawyer or firm is never told who saved them. Nothing about the person leaves Recourse until they contact the lawyer and agree to share.
- **Counts, if the owner allows them,** are shown only in bands (10+, 25+, 50+, 100+) and refreshed once a day. A live exact count would let a firm work out who saved them from a change of one.

### 8.4 When the Lawyer Deletes Their Account

The saved entry stays as **Unavailable professional**, with no name kept, and is removed when the person next opens Saved or removes it. Deleting the lawyer's account is never blocked by someone having saved them.

### 8.5 Data

`saved_profiles`:
- `owner_user_id`;
- `target_profile_id`, nullable so the tombstone in 8.4 can keep the row;
- `created_at`.

An owner can save a target only once. Part of the owner's account export, and deleted with the owner's account.

## 9. Notifications Instead of Updates

### 9.1 Filters

The notifications page gets two filters: **Needs You** and **Saved**. There is no feed and no separate Updates page. The chat stays the home screen.

| Filter | Notification types |
|---|---|
| Needs You | The six existing types: `screening_requested`, `screening_updated`, `exact_consent_requested`, `request_held`, `review_needed`, `consultation_update` |
| Saved | `saved_profile_changed` |

### 9.2 New Notification Type

operations Requirement 35 covers only events that need a person to act. It needs widening to include notices about saved profiles.

| Type | Object type | Object id | Status codes | Deduplication key |
|---|---|---|---|---|
| `saved_profile_changed` | `saved_profile` (new) | The saved row's id | `verification_lapsed`, `unpublished`, `suspended`, `deleted`, `firm_inactive` | Saved row, status code, day |

The object ID fits the existing 32-character column. Listing re-checks that the caller still owns the saved row (operations Requirement 35.4 and 35.5).

## 10. Verification

| Who | Verified by | Shown |
|---|---|---|
| Lawyer | The existing licence check on their profile | The Verified badge, as today |
| Firm | The firm profile's own verification record, as today. There is no firm-level verification | The Verified badge on the firm's profile. A verified domain beside the handle, never inside the badge (professional-presence Requirement 37.9) |
| Business details | Not verified | "As stated by the client", shown only to a lawyer who received them |
| Individual | No public verification | Nothing |

Rules:

- **Public pages show no verification date** (professional-presence Requirement 36.2). Whether signed-in views should say what was checked and when, for example "Licensed to practise in Lagos · checked 12 Nov 2026", is decision 1.
- **Verification is never sold.** A plan never grants a badge.
- **A check that is no longer current removes the badge when read,** and anyone who saved the profile is told within 24 hours (8.2).

## 11. Plans

All prices and allowances are **Owner decides**. This table fixes only who each plan is for and what it adds.

| Plan | For | Adds |
|---|---|---|
| Free | Everyone | The personal agent with a monthly allowance, finding a lawyer, saved profiles, business details |
| Personal | Individuals and small business owners | Specialist agents (docs/15), a larger allowance, invoices in a business's name. A day pass for one-off needs |
| Firm | Lawyers and firms, priced per lawyer | Agents, legal agents (docs/13), billing clients, the team |

Rules:

- **The account holder pays.** A person pays for their own plan, and a firm pays for its own.
- **A plan buys allowance, never authority.** It never skips a coverage, evidence, advice, consent or handover rule.
- **A plan raises allowances only within the platform ceilings** in `usage-budgets`. It never lifts a ceiling, and model-call budgets stay internal and are never a price.
- **Payment never affects lawyers' ranking,** neither saved profiles nor matches.
- **Card and mobile money,** with a free trial on card. These come from the Yamalé comparison.
- **The same gates as billing Requirement 16:** subscriptions are off by default in every deployment, need provider secrets and a live check, and need counsel review before they are turned on.
- **Separate from `billing`,** which covers lawyers charging their clients. Subscriptions need their own spec.

## 12. Order of Work

1. **Handles for everyone** (6.2), with the sign-up step and the prompt for existing accounts.
2. **Saved profiles under Profile,** with trust notices. Small, and useful to everyone.
3. **Notification filters:** Needs You and Saved.
4. **Business details** on a matter, in disclosures and on invoices (section 7).
5. **Plans and payment,** together with the docs/15 specialist agents. This needs the Subscriptions spec.

None of these steps changes who owns a matter or who can see it.

## 13. Not Planned: Business Organisations

Large businesses with legal or HR teams use **Alvary**, which already has organisations, shared matters, team permissions, single sign-on and audit export (owner decision, 2026-12-01). Recourse does not build these.

A business owner in Recourse uses their own account and adds business details to a matter (section 7). Firms keep the `firm` organisations Recourse already has.

If a real need appears later, business organisations can be reconsidered then. The earlier design (permissions, acting as an organisation, matters the business owns, enterprise features) is in commit `a09b453` of this file, so nothing is lost.

## 14. What Changes

| Area | Change |
|---|---|
| New tables | `saved_profiles`, `business_details`, subscriptions |
| Matters | Nullable copied business fields |
| Screening, share packages, briefs, quotes and invoices | Business fields copied from the approved disclosure, never read live |
| Send guard | Unshared business details blocked like unshared facts |
| Lawyer matches | The "Saved by you" group |
| Notifications | A new type, object type and status codes; the two filters; a daily detection job |
| First screen | Three choices instead of two; the dismissible business prompt; choosing a handle |
| Handles | `agent_handles` (or a sibling table in the same namespace) also names users; existing accounts get a suggested handle and a prompt |
| Frontend | Save on profiles; Saved and Your Businesses under Profile; "This is for a business" on a matter; the notification filters; all strings in five languages |

## 15. Specs This Affects

| Spec | Change |
|---|---|
| `identity-and-organisations` | Requirement 18 (three choices, the business prompt, choosing a handle). Requirement 21 (404 for business details, saved profiles and a deleted person's handle) |
| `matters-and-memory` | The copied business fields on a matter; matter export (Requirement 25) |
| `consent-and-agent-network` | Requirement 2.5 (the "Saved by you" group). Business fields in previews and hashes. Requirement 11 (`needs_reconsent` when they change). Requirement 15.12 (the send guard) |
| `screening-and-consultation` | Requirement 2 (the business name as the client party). Requirement 9 (fresh screening when it changes). The business fields in briefs, labelled "as stated by the client" |
| `professional-presence` | Saved profiles, their privacy, tombstones and trust notices. Requirement 7 (detection without a sweeper changing state). Requirements 36.2 and 37.9 only if decision 1 changes them. Requirement 14.12 and a new requirement for person handles (6.2) |
| `billing` | Requirements 2 and 5 (the business named as client from the approved snapshot). Requirement 12.2 (the business as payer) |
| `usage-budgets` | How plans set allowances within platform ceilings |
| `operations` | Requirement 29 (retention, export and deletion for the three new tables). Requirement 35 (the wider scope, the new type, object type, status codes and filters) |
| Multilingual draft | All new strings in five catalogues; sensitive-string review |
| New spec | Subscriptions |

Check for an active Kiro pass before editing any spec in `.kiro/specs/`.

## 16. Decisions Needed

1. **What a badge shows.** Whether signed-in views name the check and its date, and whether public pages keep professional-presence Requirement 36.2 (no date) and 37.9 (the domain beside the badge, not in it). Recommendation: keep both public rules, and name the check and date only in signed-in views.
2. **Saved counts.** Whether a firm sees a banded count at all.
3. **Plans:** prices, allowances, the payment providers for card and mobile money, and which country to price in first.
4. **Retention classes** for business details, saved profiles and subscription records (operations Requirement 29).

Decided:
- Large businesses use Alvary, not Recourse (section 13).
- Everyone has a handle (6.2).
- No law search page and no law-change alerts. People ask legal questions in chat and see the law there.
