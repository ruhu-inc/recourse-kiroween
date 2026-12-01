# Accounts, Organisations and Plans

Draft, 2026-12-01, for review. Nothing here is built or scheduled. The Kiroween submission closes on 4 December 2026, so all of this is post-submission work. Proposed as **D56** (D55 is already proposed by the multilingual draft), to be recorded in document 06 when the affected specs change.

## 1. Decision

The owner directed on 1 December 2026:

- **Recourse is one product for everyone,** in the way LinkedIn and X are. Individuals, businesses, lawyers and law firms use the same app and the same sign-in.
- **The name stays Recourse.** It should cover what Yamalé (yamalelegal.com) offers: legal search, documents, finding a lawyer and firm tools. Government advisory and nonprofit work, if any, belong to Ruhu, not to the product.
- **Everyone signs up the same way.** No account type is chosen at registration. A person adds a professional profile or creates a firm from their own account.
- **Save, not Follow.** A person can save a lawyer's or firm's profile to come back to it. Saved profiles are listed under Profile.
- **No feed and no separate Updates page.** Notifications get filters instead.
- **Verification stays,** and the badge says what was checked and when.
- **No business accounts yet.** A business owner uses their own account and adds business details. Business organisations, with shared matters and team permissions, are built only when a customer needs them (section 12).

## 2. Where Recourse Is Today

| Area | Today | Source |
|---|---|---|
| Sign-in | Clerk. One `users` row per person. Guest chat can be claimed into an account | `app/models/identity.py` |
| Account role | `account_role` is `personal`, `professional` or null. It chooses the first screen and grants nothing | `identity-and-organisations` Requirement 7 |
| First question | "How will you use Recourse?" with two choices | Requirement 18 |
| Organisations | `org_type` is `firm` or `legal_aid`. Only `firm` can be created | Requirements 11 and 12 |
| Permissions | A fixed set for firms: `edit`, `publish`, `review`, `intake`, `connect`, `manage_budget`, `manage_team`, `conflict_screen`. Membership alone grants nothing | Requirement 11 |
| Clerk organisations | Never used. They grant nothing, and Clerk never asks a person to create one | D53 |
| Invitations | By email, accepted only by that verified email | `FirmInvitation` |
| Lawyer profiles | Owned by a person, optionally linked to a firm | `LawyerProfile.owner_user_id`, `organisation_id` |
| Verification | Auditable records with state and expiry. Firm website domains can be verified | `Verification`, `FirmDomain` |
| Handles | Lawyer and firm agents only. None for personal accounts | [docs/14](../../docs/14-agent-handles.md) section 1 |
| Matters | Always owned by one person | `Inquiry.owner_user_id` |
| Subscriptions | Proposed for specialist agents | [docs/15](../../docs/15-specialist-agents-and-subscriptions.md) section 5 |

Individuals, lawyers and firms are already served by this model. One person can be both a client and a lawyer, and firms sit beside the person's own chats. What is missing for businesses is small: a way to say that a matter is for a business, and an invoice in the business's name.

## 3. Principles

1. **One person, one sign-in.** A person never needs a second login.
2. **The personal space is private.** No firm a person belongs to can see their own chats, matters, memory or saved profiles, whatever permissions it grants.
3. **Firms are made from a person's account.** Never at sign-up, and never through Clerk (D53).
4. **Choices choose screens. Authority comes from permissions and verification.** This is the existing rule in Requirement 7.6.
5. **Build for the customers who exist.** The core rules on who owns a matter and who can see it change only when a real customer needs it.

## 4. Who Uses Recourse

| Audience | How they use Recourse | Build |
|---|---|---|
| Individuals | Their account and personal agent | Exists |
| Small businesses and sole traders | The owner's own account, with business details (section 6) | New, small |
| Lawyers | Their account plus a verified professional profile | Exists |
| Law firms | A `firm` organisation with members and permissions | Exists |
| Large businesses with legal or HR teams | A business organisation with shared matters and Enterprise features | Later (section 12) |

## 5. Sign-Up and the First Question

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
- The business prompt can be dismissed. The person can add business details later under Profile, or when starting a matter.
- `account_role` keeps its two values. A business owner is `personal`.

## 6. Business Details

### 6.1 What It Is

- **Under Profile:** a **Your Businesses** section. A person can add one or more businesses: a name, a country and, optionally, a company registration number. A business here is a set of details, not an account. It has no members, no permissions and no agent.
- **On a matter:** when starting a matter, or later, the person can mark it **This is for a business** and pick one of their businesses. The matter still belongs to the person, and their personal agent still works on it.

### 6.2 Why a Lawyer Needs It

When a matter is for a business, the business is the client, not the person. A lawyer needs that for the conflict check and for the engagement letter.

- The business details go to a lawyer only inside a package the person approves, as a field they can see in the preview. The consent rules are unchanged.
- In screening, the business name is part of the minimal disclosure the person approves, because a conflict check needs it.
- The lawyer's view says "Client: Obi Foods Ltd, as stated by the client". The details are not verified.

### 6.3 Invoices

- The person can choose a business for their plan's invoices. Recourse's invoices then show the business's name, country and registration number.
- This is separate from the `billing` spec, where lawyers bill their clients. A lawyer's quote or invoice on a business matter names the business as the client, taken from the matter.

### 6.4 Limits

- One person owns the matter. If they leave the business, the matter goes with them.
- Colleagues can't see or work on it.

When either limit matters to a customer, that is the trigger for business organisations (section 12).

### 6.5 Data

- `business_details`: owner user, name, country, optional registration number, `created_at`. A person's own data, deleted with their account.
- On matters: an optional `business_details_id`.
- On a share package: the business fields, included in the payload hash like any other field.

## 7. Saved Profiles

### 7.1 What It Is

- **On a lawyer or firm profile:** a **Save** button beside "Talk to Agent". After saving it reads **Saved**, and pressing it again removes the profile.
- **Under Profile:** a **Saved** section listing what the person saved, each entry with its verification badge and date and with "Talk to Agent" and "Remove".

### 7.2 What Saving Does

1. **Your agent suggests saved profiles first** when a new matter fits their practice. The profile must still pass every usual filter (country, practice area, verification, availability). It is marked "Saved by you". Payment never changes the order (billing Requirement 1.6).
2. **Notice of changes that affect trust.** You're told if the lawyer's verification lapses, they leave the firm, or their agent is paused or withdrawn.
3. **Later, explanations when the law changes.** When a section you watch changes, a note on it from a firm you saved appears with the change (section 8.2). This needs firm publishing, which does not exist yet.

### 7.3 Privacy

- The lawyer or firm is never told who saved them. Nothing about the person leaves Recourse until they contact the lawyer and agree to share.
- A firm may see a total count, shown only once it reaches a threshold, for example 10, so a small count can't identify someone. **Owner decides** whether to show it at all.

### 7.4 Data

`saved_profiles`:
- the owner user;
- the target: a lawyer profile or a firm;
- `created_at`.

Each person can save a target only once. A target that is withdrawn stays in the list, marked unavailable.

## 8. Notifications Instead of Updates

### 8.1 Filters

The notifications page gets three filters: **Needs You**, **Law Changes** and **Saved**. There is no feed and no separate Updates page. The chat stays the home screen.

### 8.2 Law Changes

This needs Search the Law, which needs its own spec.

- **Watches.** A watch is recorded when a person saves a section from Search the Law, or when an agent cites a section in a matter. A watch holds:
  - its owner: the person or the matter;
  - the Open Alvary work and provision;
  - the version last seen.
- **Checking.** A scheduled worker asks Open Alvary what has changed since its last check. Open Alvary already exposes `list_changes` and `check_currentness`. Ruhu owns Open Alvary, so a "changes since" endpoint can be added there if the current ones are not enough.
- **Notifying.** Each change to a watched provision creates one `law_changed` notification, deduplicated on the watch and the new version. It carries no matter content.
- **Rechecking.** For a watch on a matter, the agent marks each earlier answer that cited the old version as out of date and offers to recheck it. This matters more than the notification itself.

### 8.3 New Notification Types

| Type | Produced when |
|---|---|
| `law_changed` | A watched provision changes |
| `saved_profile_changed` | A saved lawyer's verification lapses, they leave their firm, or their agent is paused or withdrawn |

## 9. Verification

| Who | Verified by | The badge says | Public page and handle |
|---|---|---|---|
| Lawyer | The existing licence check (`Verification`) | "Licensed to practise in Lagos · checked 12 Nov 2026" | Yes, as today |
| Firm | At least one verified lawyer, and optionally a verified domain (`FirmDomain`) | "Verified firm · okafor.law" | Yes, as today |
| Business details | Not verified | "As stated by the client", shown only to a lawyer who received them | No |
| Individual | No public verification | Nothing | No (docs/14 section 1) |

Rules:

- **Verification is never sold.** A plan never grants a badge.
- **A lapsed check removes the badge at once,** and anyone who saved the profile is told (7.2).

## 10. Plans

All prices and allowances are **Owner decides**. This table fixes only who each plan is for and what it adds.

| Plan | For | Adds |
|---|---|---|
| Free | Everyone | The personal agent, search with a monthly limit, finding a lawyer, saved profiles, business details |
| Personal | Individuals and small business owners | Specialist agents (docs/15), more searches, law-change alerts, invoices in a business's name. A day pass for one-off needs |
| Firm | Lawyers and firms, priced per lawyer | Agents, legal agents (docs/13), billing clients, the team |
| Business | Later, with business organisations | Seats, shared matters, Enterprise features (section 12) |

Rules, carried over from docs/15 section 5:

- **The account holder pays.** A person pays for their own plan, and a firm pays for its own.
- **A plan buys allowance, never authority.** It never skips a coverage, evidence, advice, consent or handover rule.
- **Payment never affects lawyers' ranking,** neither saved profiles nor search results.
- **Card and mobile money,** with a free trial on card. These come from the Yamalé comparison.
- Subscriptions are Recourse charging its customers. They are separate from the `billing` spec, which covers lawyers charging their clients.

## 11. Order of Work

1. **Saved profiles under Profile,** with notices when a saved lawyer's verification lapses or they leave their firm. Small, and useful to everyone.
2. **Notification filters:** Needs You, Law Changes, Saved.
3. **Business details** on a matter and on the plan (section 6).
4. **Search the Law,** which needs its own spec, and then **law-change alerts with rechecks** (section 8.2). This is where Recourse goes further than Yamalé, because Open Alvary is Ruhu's.
5. **Plans and payment,** together with the docs/15 specialist agents.
6. **Business organisations,** only when the trigger in section 12 is met.

Steps 1 to 5 don't change who owns a matter or who can see it.

## 12. Later: Business Organisations

**Trigger:** a customer whose staff must work on the same matters, and who needs those matters to stay with the company when someone leaves. In practice, an HR or legal team in a larger company, sold directly with Enterprise features.

The design, kept here so nothing is lost by waiting:

### 12.1 Organisations and Permissions

- Add `business` to `org_type`, with a country, an optional registration number and a domain. A person's existing business details can become the organisation's details.
- `POST /v1/organisations` with `org_type`, `name` and `country`. It replaces `POST /v1/professional/firms`, which stays as an alias for firms.
- `FirmInvitation` becomes `OrganisationInvitation`, otherwise unchanged.
- A separate permission set for businesses, checked only against a business:

| Permission | Allows | Founder gets it |
|---|---|---|
| `manage_team` | Invite and remove members, change permissions | Yes |
| `manage_billing` | Choose the plan, pay, see invoices | Yes |
| `create_matter` | Start a matter for the business | Yes |
| `see_all_matters` | See every matter the business owns | Yes |
| `share` | Approve sharing a business matter with a lawyer | Yes |
| `save_profiles` | Save and remove lawyers and firms for the business | Yes |

### 12.2 Acting As

- The account menu switches between "yourself" and each organisation the person belongs to.
- The client sends the account it is acting for with each request, for example in a `Recourse-Acting-As` header. The server checks an active membership of an active organisation on every request. An unknown or lapsed value returns 404, as "not yours" does (Requirement 21).
- Each change records both the person and the organisation.
- Switching never moves data.

### 12.3 Matters the Business Owns

- Add `owner_organisation_id` beside `owner_user_id`. When it is set, the business owns the matter and `owner_user_id` records who created it. A matter never changes owner.
- **Who can see it:** its creator, members with `see_all_matters`, and members it is shared with inside the business.
- **Which agent works on it:** one agent for each business, a new `agent_type` of `business`, with its own memory partition. A member's personal agent never sees business matters, and the reverse.
- **Sharing with lawyers:** only a member with `share` can approve. The consent record names both the person and the business.
- **Deletion:**
  - Deleting a member's account never deletes the business's matters.
  - Closing a business reuses matter deletion for each matter (`.kiro/drafts/cued-lessons/02-account-deletion.md`).
  - The last member with `manage_team` can't leave until someone else holds it.

### 12.4 Enterprise Features

- **Single sign-on** through Clerk's enterprise connections. It decides only how a person proves who they are. Membership and permissions still come from Recourse's tables (D53).
- **Joining by domain.** A person signing in with the business's verified email domain is *offered* the chance to join. They are never added automatically, and they get no permissions until a member with `manage_team` grants them.
- **Audit log export** of who acted for the business and when, with no matter content.
- **A choice of data region** and an admin console.

### 12.5 Business Verification

Optional, at this stage: the company register number and a verified domain, with the badge "Verified business · registered in Nigeria". It exists for trust between parties, not as a public status.

## 13. What Changes in Steps 1 to 5

| Area | Change |
|---|---|
| New tables | `saved_profiles`, `business_details`, `law_watches`, subscriptions |
| Matters | Optional `business_details_id` |
| Share packages and screening | The business fields, when a matter is for a business |
| Notifications | Add `law_changed` and `saved_profile_changed`; add the three filters |
| First screen | Three choices instead of two |
| Frontend | Save on profiles; Saved and Your Businesses under Profile; "This is for a business" on a matter; the notification filters |

## 14. Specs This Affects

| Spec | What changes |
|---|---|
| `identity-and-organisations` | Requirement 18 (three choices). Requirements 11 and 12 only at step 6 |
| `matters-and-memory` | The business details on a matter. Organisation ownership only at step 6 |
| `consent-and-agent-network` and `screening-and-consultation` | The business fields in packages and the minimal screening disclosure |
| `professional-presence` | Saved profiles and badge wording |
| `billing` | A lawyer's invoice names the business as client when the matter says so |
| `usage-budgets` and a new subscriptions spec | Plans, kept separate from `billing` |
| `operations` | Retention and deletion of business details and saved profiles (Requirement 29) |
| docs/15 | Plans beside the specialist agents |

Check for an active Kiro pass before editing any spec in `.kiro/specs/`.

## 15. Decisions Needed

1. **Personal handles.** Recommendation: none by default. A person may choose to claim one only to publish or to be found, and it is never linked to their matters. docs/14 currently says no handles for personal accounts.
2. **Saved counts.** Whether a firm sees how many people saved it, and the threshold.
3. **The trigger for business organisations.** Whether section 12's trigger is the right one, or whether a number of seats should also count.
4. **Plans:** prices, allowances, and which country to price in first.
