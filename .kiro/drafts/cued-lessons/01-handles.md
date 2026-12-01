# 01 Handles

Draft, 2026-12-01, for review. Part of [Lessons From Cued](README.md).

## Summary

Recourse's handle design ([docs/14](../../../docs/14-agent-handles.md)) and its code already avoid every mistake found in Cued. This document records those mistakes, so the reasons behind docs/14 have a real example. It also proposes two small UI fixes and two guard tests.

Cued gives every person a username: `@name`, 3–18 characters, letters, numbers and hyphens, changeable once every 30 days. Recourse gives handles only to published lawyer and firm agents (docs/14 section 1), so its risk is higher: a handle tells a client who they are about to share a legal matter with.

## What Cued Got Wrong, and What Recourse Does

| # | Cued | Status | Recourse today |
|---|---|---|---|
| 1 | **The rules live in four places that disagree.** The app allows 3–18 characters (`lib/features/profile/domain/models/username_validation.dart`), the availability query 3–30 (`backend/src/graphql/modules/user/queries/checkUsernameAvailability.ts:24`), and the REST route allows capital letters. The GraphQL `updateUser` path neither lowercases nor checks the format (`backend/src/graphql/modules/user/mutations/updateUser.ts:65-105`). PostgreSQL's unique index is case-sensitive, so `Hale` and `hale` can both exist. | Checked | One module, `app/services/handles.py`, that every write path calls (docs/14 principle 7). Lowercase only, enforced by a check constraint. |
| 2 | **The 30-day limit is a check, then a separate write.** Two quick requests can both pass. The app's `canChangeUsername` always returns `true` (`username_service.dart:180`), and the change page sets the countdown to 0 with the note "always allow username change since backend doesn't enforce cooldown" (`change_username_page.dart:44-48`). The backend does enforce it, so people only learn about the limit from an error. The app then recognises that error by matching its text, against two different wordings. | Checked | The limit is a condition inside the same `UPDATE` as the rename (`handle_service.py:390-395`). A rename too soon returns `429 rename_too_soon`. The UI shows "can change after <date>" and hides the Change button until then. |
| 3 | **The old username is freed at once,** and the screen tells people so: "Your old username will become available for others to use after you change it" (`change_username_page.dart:358`). Anyone can then claim it, and old links and mentions now lead to them. | Checked | The old handle becomes `previous`, keeps resolving with a "moved" result, and can never be claimed by anyone else (docs/14 principle 1). |
| 4 | **Usernames are copied into other rows** and go stale after a rename: `reporterUsername`, `subjectOwnerUsername`, `lastReviewerUsername`, `createdByUsername` in `prisma/schema.prisma`, and the `authorSnapshot` JSON on posts, cues, replies, messages and notifications. | Checked | Reviews and inquiries look the handle up when they are shown (`app/api/reviews.py:92`, `app/api/inquiries.py:103`). The one copy is `payee_handle` on quotes and invoices, which is right: a financial record should show who issued it. |
| 5 | **Mentions are stored by user ID with text positions,** which is good. But the older text parser is `/@[\w]+/g` (`createPost.ts:172`), which stops at a hyphen, although usernames may contain one. `@jane-doe` becomes a mention of `@jane`. | Checked | No mention parsing yet. `/v1/lawyer-matches?q=@x` passes the whole query to `handle_service.resolve`, so it is not affected. |
| 6 | **Suggestions break the rules.** They include `name_2026`, with an underscore that the validator refuses, and `name-real` and `name-official`, which suggest a status (`username_validation.dart:135-140`). The reserved list is matched exactly, so `official` is refused but `jane-official` is offered. | Checked | Suggestions come from the same module, are checked before they are shown, and never contain status words (docs/14 section 9). |
| 7 | **The availability check caches answers for 5 minutes** on the device, and on any network error it reports the name as taken. | Checked | Checked 300 ms after the last keystroke, late answers ignored. On failure the field says "Couldn't check right now" and the server decides on save. |
| 8 | **Profile links mix two forms:** `/u/<username>` and `/profile/<id>` (`lib/core/platform/web/web_deep_links.dart:57-60`). A link by username breaks after a rename. | Checked | Links and references use the agent ID. The handle is looked up when shown (docs/14 principle 8). Public pages at `/@handle` follow a moved handle. |

## What Cued Got Right

- **A name made for you at sign-up costs nothing to change.** Cued doesn't start the 30-day clock until onboarding is complete (`updateUser.ts:101-105`). Recourse does the same: a draft agent changes its pending handle freely, and a migrated agent's first rename doesn't count (docs/14 sections 6 and 7).
- **"Your own name counts as available."** Cued's `excludeUserId` matches Recourse's optional `profile_id` on `GET /v1/handles/check`.

## Proposed Changes

Changes 1 and 2 were approved and made on 2026-12-01, in the working tree and not yet committed. Changes 3 and 4 still need approval.

1. **Done: the rename form shows the actual date.** The agent and firm rename forms said "You can change it again in 30 days". They now say "You can change it again after <day>" (`nextRenameDay()` in `frontend/src/lib/handles.ts`), as docs/14 section 9 asks.
2. **Done: rename errors are worded for people.** The agent forms showed `String(e)` with only `Error: ` removed, so a dropped connection read "TypeError: Failed to fetch". A plain switch to `friendlyError()` would have been worse in one way: it turns every 429 into "Recourse is busy", and the server uses 429 for `rename_too_soon` and `limit_reached`. The firm form already had that problem. Both forms now use `handleSaveError()`, which:
   - keeps the server's refusals as written;
   - names the day for "too soon" when it is known;
   - passes sign-in, connection and server faults to `friendlyError()`.

   Tests are in `frontend/tests/handles.test.mjs`.
3. **Guard test: no new copies of a handle.** Go through the SQLAlchemy metadata and fail if any column whose name ends in `handle` sits outside `agent_handles`, `organisations` and an allow-list that starts with `billing_quotes.payee_handle` and `billing_invoices.payee_handle`. Each allow-list entry gets a one-line reason. This stops Cued's mistake 4 coming back quietly.
4. **Guard test for any future `@` parsing.** If agent replies or peer messages ever turn `@handle` into a link, test that `@hale-okafor-housing` is read as one handle, and that a trailing full stop or comma is not part of it.

## Not Proposed

- **Personal handles.** Still out of scope (docs/14 section 12). If they are ever added, Cued shows the cost: every place that shows a person's name then needs the moved-handle rules too.
- **Username trading or premium names.** Both are on Cued's future list. Each breaks principle 1, so neither should come to Recourse.
