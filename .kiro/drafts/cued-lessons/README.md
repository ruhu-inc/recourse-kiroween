# Lessons From Cued

Draft, 2026-12-01, for review. No code was changed. Nothing here is a decision. Each document lists what it asks the owner to decide.

Cued is an earlier app by the same owner: a community safety app built with Flutter, a Node/TypeScript GraphQL backend, PostgreSQL and Firebase. Its repository is at `/Users/ijidailassa/projects/cued-app`. This folder records what Recourse can learn from it in four areas.

| Document | Question it answers | Main recommendation |
|---|---|---|
| [01 Handles](01-handles.md) | Is there anything Recourse's handle design is missing? | Almost nothing. Recourse already avoids every mistake Cued made. Two small UI fixes and two guard tests. |
| [02 Account Deletion](02-account-deletion.md) | What should deleting an account do? (`mobile-app` open question 9) | A proposed answer: a deletion request that runs as a durable task, a rule for every table that refers to a person, and wording that matches what the platform really does. |
| [03 Notifications and Push](03-notifications-and-push.md) | What should Recourse copy or avoid when it adds push (`mobile-app` Requirement 11)? | One list of types used everywhere, alert pushes with fixed wording, preferences the server enforces, and a device test before launch. |
| [04 What Happens Next](04-what-happens-next.md) | How should the app tell a person what happens after they act? | Never confirm what the server did not do, and never promise a notice that no event sends. |

## Method

- **Cued:** read the code, the Prisma schema, the fix and analysis notes at the repository root and `git log`. Nothing was run, and nothing was tested on a device.
- **Two readings:** handles and account deletion were read directly. Notifications, messaging and email were read by a second pass, then its three largest claims were checked again in the code: the realtime topic mismatch, the menu actions that show success without calling anything, and the idempotency key the app never sends. One claim was corrected: the server does accept an idempotency key through a GraphQL plugin, but the app never sends one.
- **Recourse:** read `docs/14-agent-handles.md`, the `operations`, `professional-presence` and `mobile-app` specs, `.kiro/drafts/mobile-app.md`, `backend/app/services/handle_service.py`, `backend/app/services/notifications.py`, `backend/app/models/notification.py` and `frontend/src/components/ProfessionalBuilder.tsx`.
- **Labels:** **Checked** means read in the code and confirmed. **From reading** means found by reading the code but not run, so it may behave differently at run time.

## Where These Could Go

| Draft | Possible home after review |
|---|---|
| 01 | Two tasks in `professional-presence` |
| 02 | The answer to `mobile-app` open question 9, plus a design section for Requirement 14 |
| 03 | Design notes for `mobile-app` Requirements 8 and 11, and one task in `operations` for the producers that are missing today |
| 04 | A short addition to `docs/design-system.md` beside `friendlyError()` |
