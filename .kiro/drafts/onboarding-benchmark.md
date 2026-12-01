# Sign-Up and Onboarding Benchmark

Draft, 2026-11-28. No code was changed as part of this report. It replaces area 7 of `ux-benchmark.md`, which predates guest chat.

## Method

- **Recourse, signed out:** walked on production (getrecourse.tech) at phone and desktop widths. Sign-in was not completed, because that would create an account.
- **Recourse, after sign-in:** read from `AuthGate.tsx`, `App.tsx`, `Onboarding.tsx`, `AppSidebar.tsx` and `ProfessionalBuilder.tsx`.
- **References:** sign-up and onboarding flows on Mobbin (web).
  - Social apps: Threads, LinkedIn, Buffer.
  - AI chat apps: Grok, Pi.
  - Two-sided marketplaces: Upwork, Contra.
  - Professional AI profiles: Delphi.
  - Verification: Remote, Care.com.
- **Steps:** a step is one screen or one decision. Times spent waiting, for an email or for a review, are listed separately.

Guest chat is off on production (`GUEST_CHAT_ENABLED` is not set), so the "today" columns describe that state.

---

## 1. People With a Legal Problem

### Steps to a first useful reply

| App | Steps | Path |
|---|---|---|
| [Grok, chatting without signing up][grok-guest] | **1** | Type and send. The answer arrives, with Sign up and Sign in buttons in the corner. |
| [Threads][threads] | 2 | Continue with Instagram, then Join. |
| [Pi][pi] | 4 | Try Pi, enter email, click the link in the email, then a chat that greets you by name. |
| [Grok sign-up][grok-signup] | 4 | Google, X, Apple or email; verify email; then a home page that greets you by name. |
| **Recourse with guest chat on** | **1** | Type and send. Sign-in is asked for only on Save chat, after the free replies, or for documents and lawyers. The chat moves into the account. |
| **Recourse today** | **5–6, and the message is typed twice** | Type and send → "Sign in to start your chat" → Google, or email and code → "How will you use Recourse?" and Continue → type the message again. |

### What Recourse does well

- **No wall before the composer.** The signed-out home page is the composer, with three starters in a client's own words. That's the same pattern as Grok and Perplexity.
- **One sign-in card for new and returning people.** The Clerk card is titled "Continue to Recourse" and offers Google or email. That matches [Upwork's "Let's get started"][upwork-onboarding], and no one has to choose between sign-in and sign-up.
- **The sign-in prompt says why.** "Your agent needs an account to reply" is clearer than Threads' generic "Say more with Threads".

### Gaps

1. **The message is lost at sign-in, although the dialog says it stays.**
   - The dialog says "What you typed stays in the box."
   - In the code, two things lose it:
     - `AuthGate` remounts the whole app when the session changes (`<Fragment key="guest">` becomes `key="account"`).
     - Google sign-in is a full-page redirect.
   - The words are carried across only when a guest chat exists (`handoff.draft`). With guest chat off, none does.
   - Not seen end to end, because sign-in wasn't completed. Every reference that asks for sign-in at send time keeps the prompt.
2. **The role is asked although the person already answered it.**
   - Someone who sent a legal problem has said they're here for their own matter.
   - After sign-up they still get "How will you use Recourse?" (`role === null` when there are no matters and no saved role).
   - None of the consumer references asks this.
3. **The menu says chats are "deleted after 24 hours" while guest chat is off.** This is fixed in commit `69c08ed` and waits for the frontend release.

---

## 2. Lawyers and Firms

### Steps to a live, public agent

| App | Steps | Notes |
|---|---|---|
| [Contra, freelancer][contra] | 6 | "What brings you to Contra?" → email code → three steps marked "Step 2/3" → profile. "Change account type" is always visible. Portfolio import from Dribbble or Behance. |
| [Upwork, freelancer][upwork-freelancer] | about 18 | Sets expectations up front: "It only takes 5–10 minutes… We'll save as you go". Offers "Import from LinkedIn", "Upload your resume" or "Fill out manually (15 min)". "Skip for now" on every question. |
| [Delphi][delphi] (closest analogue: an AI that answers for a professional) | about 24, mostly optional | Name → identity check → "Connect your accounts" (LinkedIn, website, YouTube…) so the AI learns from what already exists → public profile with suggested questions. A progress bar throughout. |
| [LinkedIn][linkedin] | about 40, mostly skippable | One field per screen, then a home page with "1/5 complete" and Update profile. |
| **Recourse today** | **about 12, plus an unknown wait** | See below. |

**Recourse today:**
1. Find "Are you a lawyer or firm?". It's at the bottom left on desktop and inside the menu on phones.
2. "Sign in to set up your practice" → Sign in.
3. Google, or email and code.
4. "How will you use Recourse?" is asked again, because the choice wasn't carried through sign-in.
5. Who it acts for, name, handle, where you practise and areas of law.
6. The builder conversation covers seven required topics: purpose, approved services, intake questions, availability, service enquiries, case-specific requests and review keywords.
7. Verify: bar or regulator number, or a link.
8. **Wait for an operator to approve.** Publishing shows "Waiting for account verification", with no time given.
9. Run a simulation.
10. Publish, then confirm.

### What Recourse does well

- **The setup form shows three stages:** Who it acts for, Describe your work, Test and publish. It's the same idea as Contra's "Step 2/3".
- **The handle is suggested from the name,** and availability is checked while typing.
- **The Publish button says what's still missing** ("Still needed: Availability, Intake questions"). That's clearer than a disabled button with no reason.
- **Verification asks for little:** one number or link, with no ID photo. That's lighter than [Care.com][care-verify] or [Remote][remote-verify].
- **One account serves both roles,** and "Use Recourse for my own matters only" lets a lawyer switch back.

### Gaps

1. **The lawyer path is hard to find.**
   - Every marketplace reference asks "client or professional?" on its first screen: [Contra][contra], and [Upwork's "Join as a client or freelancer"][upwork-onboarding].
   - Recourse's only entry is a small item in the sidebar footer.
2. **The choice is lost at sign-in.**
   - For a signed-out visitor, `chooseRole` asks for sign-in and returns. It doesn't save the role or add `?start=practice`.
   - So the lawyer is asked the role question again and isn't taken to Agents.
3. **No time estimate, no saved-progress promise and no import.**
   - Seven topics in a conversation, with no indication of how long it takes.
   - Upwork and Delphi both start from what the professional already has (LinkedIn, CV, website) and say how long it takes.
4. **Verification blocks the finish line, and the wait isn't stated.**
   - Evidence is asked for near the end, below the builder.
   - Approval is manual, and nothing says how long it takes or that an email will follow.
   - [Remote][remote-verify] shows verification as one task in a checklist with "67% complete".
   - [Care.com][care-verify] asks only when it's needed and says "It only takes a moment".

---

## Recommended Changes

Ranked by impact for the effort. **S** is under a day, **M** a few days, **L** a week or more.

| # | Change | Who | Impact | Effort |
|---|---|---|---|---|
| 1 | **Turn on guest chat.** Measure `TRUSTED_PROXY_HOPS` on production first. This takes a person from 5–6 steps to 1. | People | High | S (ops) |
| 2 | **Keep the typed message through sign-in.** Save the composer text to `sessionStorage` before opening Clerk, and restore it once signed in. Until then, the dialog shouldn't promise it. | People | High | S |
| 3 | **Carry the chosen path through sign-in.** Before opening Clerk: <ul><li>"Set up your practice" saves the role and adds `?start=practice`.</li><li>Sending a message counts as choosing personal.</li></ul> Ask "How will you use Recourse?" only when nothing was chosen. | Both | High | S |
| 4 | **Put "For Lawyers" in the signed-out header** beside Sign in, opening the practice path. Optionally add a short public page explaining the professional side. | Lawyers | Medium | S |
| 5 | **Ask for verification evidence in step 1** (beside "Where you practise"). Say how long review takes and that an email follows. Let the lawyer build and test while waiting. | Lawyers | High | S–M (needs a review-time commitment) |
| 6 | **Show the builder's seven topics as a checklist with progress** ("4 of 7"). Add a line up front: "About 10 minutes. Saved as you go." | Lawyers | Medium | S |
| 7 | **Start the agent from the lawyer's existing page.** Paste a firm website, directory listing or LinkedIn URL, and the builder proposes purpose, services and areas for the lawyer to confirm, as Delphi and Upwork do. | Lawyers | High | L |

## Guardrails

- Borrow structure only. Keep the monochrome look, Title Case labels and Recourse's wording rules.
- Nothing here relaxes verification. Changes 5 and 6 only move it earlier and make the wait visible.
- An imported page (change 7) is a proposal the lawyer confirms field by field. It's never published unseen.

## Reference Index

[grok-guest]: https://mobbin.com/flows/41ed9ec5-dbb6-4a36-b001-2c8c44cf4b7d
[grok-signup]: https://mobbin.com/flows/f733efdd-7030-4640-ae51-0edefdbcc755
[pi]: https://mobbin.com/flows/93e8dd55-2f41-41fe-8b31-d4b179e4ce7d
[threads]: https://mobbin.com/flows/b961545d-8220-494f-b074-98c37088ed3c
[buffer]: https://mobbin.com/flows/1561aa24-0193-4d5a-916c-dc8b6a1a4023
[linkedin]: https://mobbin.com/flows/46367924-7b4b-4b1e-8204-2f568f9875bc
[upwork-onboarding]: https://mobbin.com/flows/9e976f80-420c-4304-a742-ac31af025791
[upwork-freelancer]: https://mobbin.com/flows/ad2e3f6f-bc25-4d24-8e37-4648b1be36a0
[contra]: https://mobbin.com/flows/ce35e471-c2bf-441e-b290-00ea9b6d18f5
[delphi]: https://mobbin.com/flows/48eafad9-fc6d-48eb-90da-34bee6a6f77b
[remote-verify]: https://mobbin.com/flows/5774c9d9-6da9-46b3-a82d-864662920ca6
[care-verify]: https://mobbin.com/flows/8bc983bf-a6b5-445e-baf9-f153854dba14
