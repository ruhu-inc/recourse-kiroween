# 03 Notifications and Push

Draft, 2026-12-01, for review. Part of [Lessons From Cued](README.md).

This document is for `mobile-app` Requirements 8 and 11, `operations` Requirement 35, and section 5 of `.kiro/drafts/mobile-app.md`. Recourse plans to add Firebase Cloud Messaging (FCM) push, which Cued already shipped. Cued's direct messaging and email are covered briefly at the end.

Cued paths are relative to `/Users/ijidailassa/projects/cued-app`. Items marked **Checked** were confirmed in the code. Items marked **From reading** were found by reading the code and still need a run or a device to confirm.

## 1. How Cued Sends a Notification

Everything goes through `createNotification` in `backend/src/services/notification.service.ts` (lines 116-251), in this order:

1. Skip notifying people about their own actions.
2. Check the person's preference for that type.
3. Remove duplicates: the same person, type, actor and object within 24 hours.
4. Save the notification.
5. Clear the cache, publish a live update, and send push.

Other parts:

- **Preferences:** 27 types map to keys in one JSON column. Emergency, proximity-prompt and cue-verification types can't be turned off (lines 868-876).
- **Push:**
  - It goes to every active token of the person, with up to 5 retries for emergencies and 3 for everything else.
  - Retries use exponential backoff capped at 5 s.
  - A token is deactivated only for errors that are permanent (unregistered, invalid). Transient errors are retried.
- **Delivery receipts:** the app reports "delivered" and "opened" back to the server.
- **Grouping:** done in the app, for likes, reposts and follows within 48 hours, up to 5 people.
- **Cleanup:** notifications are deleted after 90 days.

## 2. What Went Wrong

| # | Problem | Status | Effect |
|---|---|---|---|
| 1 | **Live updates use two different topic names.** The service publishes on `NOTIFICATION_${userId}` (`notification.service.ts:1478`). The subscription the app uses listens on `NOTIFICATION_CREATED.${userId}` (`backend/src/graphql/subscriptions/engine.ts:282`). A third set of topic names has subscribers but no publisher. | Checked | Live updates probably never arrive. Only the 15–60 s polling fallback works. |
| 2 | **Two tap routers with different type spellings.** `NotificationNavigationService` (wired in `lib/app/app.dart`) uses mixed case and has no case for new messages, so message taps open the notification list. `NotificationHandler` uses upper case and handles messages, but nothing appears to create it. | From reading | Taps land on the wrong screen. A tap that opens the app may never be handled, and in-app banners may never show. |
| 3 | **iOS pushes are sent as background pushes with no alert** (`notification.service.ts:1801-1830`). Chat pushes on both platforms carry only data. | From reading | With the app in the background or closed, people likely see nothing. Needs a device check. |
| 4 | **Quiet hours and Do Not Disturb are saved but never applied.** No send path reads them. Two commits fixed field names that differed between app and server (`f4347d314`, `e44a0cd1d`). | From reading | The setting exists, but changing it does nothing. |
| 5 | **The queue with rate limits and email/SMS fan-out was never used.** `notification-queue.service.ts` has priorities, a 50 per hour limit per person and a dead-letter queue, but nothing calls it, and its email and SMS steps are stubs. | From reading | Only the 24-hour duplicate check actually limits notifications. |
| 6 | **Message pushes ignore the global message setting.** They check mute for each conversation, but not the person's `messageNotificationsEnabled`. | From reading | Turning messages off doesn't stop message pushes. |

The common cause: **the app and the server disagreed about names,** and no test sent a notification from creation through to a running client.

## 3. Where Recourse Stands

- **One entry point that removes duplicates:** already built. `create_notification` (`app/services/notifications.py:182`) writes inside the caller's transaction, with `ON CONFLICT (dedup_key) DO NOTHING`.
- **One list of types:** already built. `NOTIFICATION_TYPES` (`app/models/notification.py:32`) holds 6 types, checked on creation (`notifications.py:170`).
- **No content in notifications:** already required (`operations` Requirement 35.3, `mobile-app` Requirement 11.2). Cued's generic message push text, "You have a new message", shows this works in practice.
- **Polling:** the web app polls notifications every 15 s, and there is no live channel. That is the same fallback that kept Cued working.
- **Gaps** (from `.kiro/drafts/mobile-app.md` section 5, item 4):
  - Nothing creates a notification for a settled agent reply, a direct chat message, a task waiting on the person, or a finished document scan. `conversation_work` never calls `create_notification`.
  - The types `task_waiting` and `task_updated` exist, but nothing produces them.
  - There are no preferences and no quiet hours.

## 4. Recommendations for Push

1. **Share one list of types between the server, the payload, the tap router and preferences.** Generate the TypeScript list from `NOTIFICATION_TYPES` (or from the OpenAPI file the mobile draft proposes). Add a test that fails when a type has no route or no label. This prevents Cued problems 1, 2 and 4.
2. **One tap router.** Hold a tap that arrives before sign-in or before the app is ready, and replay it afterwards. Cued's pending-notification replay is the pattern; `mobile-app` Requirement 11.5 already asks for "after sign-in".
3. **Send visible alert pushes** with fixed wording, such as "Your agent has an update", and an opaque ID. Use data-only or background pushes only for silent refresh, and never rely on them to show anything. This prevents Cued problem 3.
4. **Handle tokens the way Cued does:**
   - Retry transient errors with a limit.
   - Drop a token only on a permanent error.
   - Delete tokens on sign-out and on account deletion.
   - Record delivered and opened for monitoring, with no content.
5. **Only offer a preference the server enforces.** Quiet hours apply where pushes are sent, with a test for each type. Agree with the owner which types, if any, can't be turned off. Cued's emergency class is the model, and for Recourse the candidates are deadlines and requests that need consent. Remember that a notification is never consent (`mobile-app` Requirement 10.4).
6. **Add the missing producers before push,** so push isn't wired to events that never fire: settled replies, direct chat messages, `task_waiting`, and scan finished. Each goes through `create_notification`, and push follows from the outbox (`mobile-app` Requirement 11.3).
7. **Test on real devices before launch,** on iOS and Android, with the app in the foreground, in the background and closed: the alert shows, the tap opens the right screen after sign-in, and the lock screen shows no content.
8. **Test from end to end in CI:** create a notification, then show it is listed through polling and handed to the push sender. Cued had no such test, and its live channel was broken without anyone noticing.

## 5. Direct Messaging (Cued's Signal-Protocol Chat)

Recourse does not plan end-to-end encrypted chat. If it ever does, Cued's history is the warning. Most failures came from the app and the server disagreeing, not from the encryption itself:

- **Key storage:** keeping about 100 key items in the iPhone Keychain caused a 2–5% message failure rate and corruption. It was moved to an encrypted database.
- **Device lists:** the app filtered devices by last activity but the server didn't, which caused an endless loop of 409 responses. Fixed by trusting the server's list and retrying once.
- **Rate limits:** a global limit of 100 per 15 minutes throttled chat, because one send takes three or more calls. Chat got its own limit.
- **Key rotation:** the server answered 403, which caused endless retries and then 429s.
- **Message order:** the next number is computed as `max + 1` with no unique constraint (`sequence-service.ts`). Two sends at once can get the same number (from reading).

Lessons that apply now:
- Size rate limits to real multi-call workflows.
- Put a hard stop on every retry loop.
- Let the server's state win.

## 6. Email

- Cued sends email through Postmark over SMTP, with only two templates, both for data export.
- Sign-up verification and password reset come from Firebase.
- One SMTP DNS failure once failed whole exports. The fix made email best-effort: the export stays ready in the app.

The lesson for Recourse, which already keeps email as `not_built` under `operations` Requirement 35.8: email, like push, must never be the only record of an event.

## 7. Decisions Needed

1. Which notification types, if any, can't be turned off (`mobile-app` open question 3).
2. The fixed push wording for each type.
3. Whether the missing producers in section 3 are built before push, or as part of it.
