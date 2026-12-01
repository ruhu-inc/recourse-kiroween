# 02 Account Deletion

Draft, 2026-12-01, for review. Part of [Lessons From Cued](README.md).

This is a proposed answer to `mobile-app` open question 9 ("What account deletion does") and a design sketch for `mobile-app` Requirement 14. Both app stores require deletion from inside the app. Recourse has no account deletion endpoint today. Every period and every keep-or-delete choice below is marked **Owner decides**, because `operations` Requirement 29.2 and `professional-presence` Requirement 32.3 forbid inventing one.

## 1. What Cued Does

The code is in `backend/src/services/account-deletion.service.ts`, `backend/src/jobs/account-deletion.job.ts` and `lib/features/settings/`. All of it is **Checked**, except where marked.

1. **It promises an undo it cannot give.** The confirmation says "You can reactivate within 30 days by logging in" (`privacy_settings_page.dart:806`), and the screen after it repeats the promise (line 982). But the request deletes the Firebase sign-in at once (`account-deletion.service.ts:55`). It also overwrites the email and username in the same request (lines 118-127), and the server has no `cancelAccountDeletion`, although the app calls one (`privacy_service.dart:235`). Nobody can log back in, and nothing could restore them if they did.
2. **The steps run in a fragile order.** The Firebase deletion runs before the database transaction, and its failure is logged and ignored (line 65). If the transaction then fails, the person can't sign in, but the account is still whole.
3. **It doesn't confirm who is asking.** The API requires a password but ignores it for Firebase users (lines 45-46). Nothing on the server checks that the person signed in recently.
4. **The username is freed at once,** renamed to `deleted_user_<8 characters>` (line 123). Someone else can claim the old name immediately.
5. **The final deletion probably fails for most people.** From reading: the nightly job nulls the author on posts, cues, replies, messages and notifications, then deletes the user (lines 140-171). But 23 links to the user table declare no delete rule, and 13 of them are required, including Like, Bookmark, Mention, SafetyConversation and ModerationEvent. Prisma refuses to delete a row that such links still point to. Anyone who ever liked a post would fail every night, logged and never alerted.
6. **The job may not run reliably.** It is a `node-cron` timer inside the API process on Cloud Run, so it may run on several instances or on none when the service scales to zero. Cued already moved device cleanup to Cloud Scheduler for this reason (commit `32998de29`).
7. **What it does well:**
   - Content stays readable under "Deleted User", because each post carries a snapshot of its author.
   - The data export covers 12 categories in 4 formats, and explains that end-to-end encrypted message content can't be exported.
   - The "export ready" email is best-effort, and the download is always available in the app.

## 2. Where Recourse Starts

- **Matter deletion already exists** and is the right building block. `DELETE /v1/inquiries/{id}` returns a status with a state, `outstanding_retention_classes`, `retained_windows` and intents (`app/api/schemas.py:732`). Account deletion should reuse it for each matter, not rebuild it.
- **Deleting a person directly would fail too.** 115 links to `users.id` across the models declare no delete rule, so a plain `DELETE FROM users` fails as soon as any of them points at the person, as Cued's does. That is safe, because nothing is lost by accident. It also means account deletion needs an explicit rule for every one of those links.
- **Some references are plain text,** not foreign keys, such as `payee_principal_key` on billing rows. They need rules too.
- **Handles stay.** `professional-presence` Requirement 32.2 already keeps a handle that has been active, even after erasure.
- **There are no device tokens yet.** `mobile-app` Requirement 11.1 already says to forget them on account deletion.
- **Retention classes are provisional** ([docs/retention-policy.md](../../../docs/retention-policy.md)). The "keep" rows in section 3.4 should point at those classes once they are approved, not at new periods.

## 3. Proposal

### 3.1 Principles

1. **The wording describes what the platform does.** Each sentence on the deletion screen is backed by a test of that behaviour. Cued's main failure was a promise the backend couldn't keep.
2. **Record the request first, act later.** The request is a durable row. Each step after it runs on the existing worker, can be retried safely, and is recorded. Nothing depends on a timer inside the API.
3. **Every reference to a person has a written rule:** delete, anonymise, or keep with a reason. A test enforces it.
4. **Separate actions stay separate.** "Delete a matter" and "Delete my account" are different, as `operations` Requirement 29.8 requires.
5. **Keep it honest about what can't be undone or recalled.**

### 3.2 States

```
requested ──(grace period ends or person confirms now)──► erasing ──► completed
    │                                                        │
    └──(person cancels during grace period)──► cancelled      └──(step fails)──► retrying ──► erasing
```

- **`requested`:**
  - Sign-in sessions are ended through Clerk, and the Clerk user is locked, not deleted.
  - Device tokens are deleted.
  - Published agents are unpublished, so their handles show "This agent isn't available right now".
  - Open mandates, pending shares and held requests are withdrawn.
  - Professionals with open matters get a content-free notice.
- **`erasing`:** each matter goes through the existing matter deletion. Then the account-level rules run (section 3.4), and the Clerk user is deleted last.
- **`completed`:** the status says what remains and until when: retained classes and the backup window (`operations` Requirement 29.6).
- **`cancelled`:** only possible while `requested`. The person signs in again and confirms. Clerk unlocks the user, and agents stay unpublished until the owner publishes them again.

### 3.3 Grace Period

| Option | What it means | Notes |
|---|---|---|
| (a) None | Erasing starts on confirmation | Simplest. Nothing can be cancelled, and the wording must say so. |
| (b) A fixed period, then automatic | The account is locked at once and erased when the period ends | Cancelling needs a sign-in path for a locked Clerk user. Clerk supports locking and unlocking a user; confirm this before building. |

**Owner decides:** (a) or (b), and the length of (b). Whichever is chosen, the wording comes from it. Check the current App Store and Google Play rules on how long deletion may take before choosing (b).

### 3.4 Rules for Each Kind of Record

| Record | Proposed rule | Owner decides? |
|---|---|---|
| Matters, facts, memory, summaries, embeddings | The existing matter deletion, for every matter | No |
| Uploaded documents and their stored generations | The existing matter deletion, plus the reconcile sweep (`operations` Requirement 29.4) | No |
| Device tokens, notifications for the person | Delete when the request is made | No |
| Clerk user | Lock when the request is made, delete last | No |
| Packages already delivered to a lawyer | Kept by the receiving firm. Recourse can't recall them, and says so. | No (fact, not choice) |
| Consent and authority receipts | Keep as the receipt class requires | Yes: the retention class |
| Quotes, invoices, payments, refunds, disputes | Keep for the period the law requires. Show which and why. | Yes: the period |
| Audit and operational logs | Keep under the audit class. Replace the person's ID with a stable pseudonymous ID if allowed. | Yes |
| A professional's published agent | Unpublish. The handle stays with the account (`previous`/unavailable). | Yes: delete the agent or keep it unpublished |
| A firm the person solely owns | Block deletion until ownership moves or the firm is closed, and say which | Yes |
| Work done by the firm's legal agents | Belongs to the firm, not the person; unchanged | Yes: confirm |
| Peer messages with other agents | The person's side follows matter deletion; the other firm's copy is theirs | Yes: confirm |

### 3.5 Coverage Test

Cued's deletion failed silently because a new table could refer to a person without anyone writing a rule for it. Proposed guard:

- A single registry, `app/services/account_deletion_rules.py`, maps every `(table, column)` that refers to a person to one of `delete`, `anonymise`, `via_matter_deletion` or `keep:<retention class>`.
- A test walks the SQLAlchemy metadata. It fails if any foreign key to `users.id`, or any column in a short list of known plain-text person references, is missing from the registry.
- A second test creates a person with at least one row in each registered table, runs deletion to `completed`, and checks that the `users` row is gone and only `keep` rows remain.

### 3.6 Wording

All strings are drafts. Labels use Title Case, per the project's style.

- Settings entry: **Delete Account**, with the hint "Close your account and remove your matters."
- **Confirmation screen:**
  - What is removed: your matters, facts, memory and documents.
  - What is kept, and why, from the table in 3.4. For example: "Invoices are kept for <period> because the law requires it".
  - What can't be recalled: "Packages you already sent to a lawyer stay with that firm".
  - What happens to your public agent, if you have one.
  - Grace period (b): "Your account is locked now. You can cancel until <date> by signing in. After that it can't be undone".
  - No grace period (a): "This can't be undone".
- **Check who is asking:** a fresh sign-in or Clerk's step-up verification, checked by the server, not just the app.
- **Button:** **Delete Account**. While waiting: "Deleting…", then a status page with each step and what remains.

### 3.7 Data Export

Before deletion, offer "Download my data" (`operations` Requirement 29.8 already asks for exporting the preparation record). Take two things from Cued: email the person when the export is ready but never depend on that email, and explain anything left out, with the reason.

## 4. Decisions Needed

1. Grace period: option (a) or (b), and the length of (b).
2. Retention periods for receipts, billing records and audit logs (`operations` Requirement 29).
3. A professional's published agent: delete it or keep it unpublished.
4. A firm the person solely owns: block, transfer or close.
5. Whether audit logs may replace the person's ID with a pseudonymous one.
