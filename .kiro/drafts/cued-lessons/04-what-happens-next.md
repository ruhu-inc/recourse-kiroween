# 04 What Happens Next

Draft, 2026-12-01, for review. Part of [Lessons From Cued](README.md).

This document is about how an app tells a person what happened after they acted, and what happens next. Cued shows good and bad examples of this. For Recourse it matters more: a person who believes a lawyer received their matter, or that a deadline is being tracked, will act on that belief.

## 1. Patterns Worth Copying From Cued

| Pattern | Cued's wording | Where |
|---|---|---|
| **Name the timeframe.** | "Reports are reviewed within 24-48 hours." | `lib/features/reporting/presentation/widgets/report_dialog/report_success_view.dart:78` |
| **Say what the screen will do by itself.** | "This page will automatically update once verified." | `lib/features/auth/presentation/pages/verify_email.dart:267` |
| **Show work that is waiting, with a way to see it.** | "Reply queued - will send when online", with a **View Queue** action. The queue shows each item as pending, failed or retry, then "All replies have been sent". | `lib/features/post/presentation/widgets/reply_composer_sheet.dart:715-721`, `offline_indicator.dart:295` |
| **Give the specific reason when an action is refused.** | "You are too far from this location to verify", "You have already verified this incident". | Verification widgets |

## 2. Mistakes to Avoid

| # | Mistake | Status | Example |
|---|---|---|---|
| 1 | **Confirming an action the server never did.** | Checked | "Cue reported", "User blocked", "User muted" and "Unfollowed user" each show a success message under a `// TODO: Implement` with no API call (`lib/features/cue/presentation/widgets/cue_options_sheet.dart:225-254`). A person who blocks someone believes they are protected. |
| 2 | **Promising a notice that nothing sends.** | Checked | "You'll be notified if we need more information" (`report_success_view.dart:78`). The `NotificationType` list in `prisma/schema.prisma` has no type for anything to do with reports, so nothing ever tells the reporter. |
| 3 | **Showing raw errors.** | Checked | "Failed to verify: ${e.toString()}" (`verification_button.dart:110`), "Failed to reset session: ${e.toString()}" (`session_reset_dialog.dart:93`). |
| 4 | **A queue that is never sent.** | Checked | The optimistic-update service keeps its offline queue in memory, and nothing calls `processOfflineQueue()` (`lib/core/services/unified_optimistic_service.dart:552`). Likes and follows made offline are lost without a word. A second, persistent queue in `lib/core/offline/` does this properly. |
| 5 | **The same failure worded differently in each place.** | Checked | The 30-day username limit appears with two wordings, and the app recognises the error by matching text (see [01 Handles](01-handles.md), row 2). |

## 3. Rules Proposed for Recourse

These could join `docs/design-system.md` next to `friendlyError()`.

1. **Confirm only what the server confirmed.** A success message follows a successful response, never the button press. If an action is not built, hide or disable it. Never show a placeholder that reports success.
2. **Every "we'll tell you" has a producer.** Any wording that promises a later notice ("You'll be notified when…", "We'll let you know…") names a notification type in `NOTIFICATION_TYPES` that is actually produced. A test can find such phrases in the frontend and check them against the list of produced types.
3. **Say what happens next, who acts, and when, where it is known:**
   - "Waiting for the firm's conflict check. You'll see the result here."
   - "Your agent is reading the document. This usually takes under a minute."
   - Don't invent a time. Where there is none, say who acts next.
4. **Waiting work is visible, with its state and a retry.** For uploads and sends this already exists (`mobile-app` Requirement 9.3 retries uploads under the same idempotency key). Keep the per-item state view Cued shows.
5. **One wording per failure, chosen by code, not by text.** The server returns a stable code, for example `rename_too_soon`, and the frontend maps codes to wording in one place.
6. **Never a raw exception.** This is already the rule (`friendlyError()`); [01 Handles](01-handles.md) lists one place that misses it.

Recourse already does several of these:
- `publishBlocker()` in `ProfessionalBuilder.tsx` says in a few words why Publish can't be pressed yet.
- The pending handle says "held until <date>, then public when you publish".
- `MODE_OUTCOME` tells a professional what their agent will do with each kind of message.

## 4. Proposed Check

A short review of Recourse's main flows against rules 1 to 3. For each action, record the wording after it, the server event behind that wording, and any promised later notice with the notification type that sends it. Flows to cover:

- Sign-up
- Fact confirmation
- Jurisdiction confirmation
- Sending a package to a lawyer
- Screening and consent
- A held reply
- Quote and invoice
- Document upload
- Matter deletion

This is one session of reading, and it would feed the missing producers listed in [03 Notifications and Push](03-notifications-and-push.md), section 3.

## 5. Decisions Needed

1. Whether rules 1 to 6 join `docs/design-system.md`.
2. Whether to run the check in section 4 before the mobile work starts.
