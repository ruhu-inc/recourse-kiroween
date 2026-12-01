# Recourse UX Benchmark

Draft, 2026-11-24. No code was changed as part of this report.

## What this is

This report compares Recourse's main screens with comparable apps on Mobbin, area by area. The aim is to borrow interaction patterns and information layout, not looks. Every change proposed here keeps Recourse's own warm design and house rules:

- Labels use Title Case through `titleCase()`.
- Blue is only for links and focus. Green is only for small marks.
- Serif headings on warm paper neutrals, as defined in `frontend/src/design/tokens.css`.

Nothing here should carry over another product's branding, colours, illustrations or a screen reproduced one-to-one.

**Method.**

- I read the Recourse screens in `frontend/src/App.tsx`, `frontend/src/AuthGate.tsx` and `frontend/src/components/`.
- For each area I pulled reference screens and flows from Mobbin (web platform) and looked at every screen cited here. Links go to the screen or flow on Mobbin.
- Effort is a rough frontend estimate: **S** is under a day, **M** is a few days, **L** is a week or more or needs backend work.

**Gaps.**

- Harvey and Legora are not on Mobbin, so neither is covered.
- Spellbook is the only legal AI product here.
- Everything else is from general AI, support, marketplace and SaaS apps. Those are cited for their structure, not because they're in the legal domain.

---

## Top 10 Changes

Ranked by impact for the effort.

| # | Change | Area | Impact | Effort | Pattern from |
|---|---|---|---|---|---|
| 1 | **Put numbered citation markers in answers.** Each marker should link to the "N sources" list and, for document sources, open the quoted excerpt in the inspector. | 2 | High | M | [Spellbook section citations][sb-section-cites], [Gemini Notebook][gemini-nb], [ChatGPT sources panel][chatgpt-sources] |
| 2 | **Make the professional Inbox one queue with real titles.** Show client, matter, reply type and how long each item has waited instead of "Draft response 1". Put views with counts on the left, and add previous/next and j/k through items. | 6 | High | M | [Intercom inbox][intercom-compose], [Linear issue with 2/5 navigation][linear-issue], [Linear grouped views][linear-views] |
| 3 | **Replace raw IDs, hashes, JSON and cents in forms with pickers.** This covers matter and document pickers, a money input, and labelling readings by name. Keep hashes under "Technical Details". | 3, 5, 6 | High | M | [Spellbook legal sources picker][sb-workflow], [Juicebox role picker][juicebox-team] |
| 4 | **Open a document beside the chat.** A wide, resizable reading pane should open from the Documents tab or a citation, with a "Focus on this file" chip in the composer. | 2, 3 | High | L | [Spellbook document beside chat][sb-doc-beside], [Spellbook files rail][sb-chat-files], [Oyster agreement overview][oyster] |
| 5 | **Merge the two ways of contacting a lawyer into one stepper.** It should keep a summary card visible: who you're contacting, what will be shared and what happens next. | 5 | High | M | [Selfridges appointment flow][selfridges-appt], [Upwork consultation booking][upwork-consult], [Calendly routing flow][calendly-routing] |
| 6 | **Turn document intake into one review screen per document.** Show the document on the left and "What Your Agent Found" on the right, with "Confirm All Points". Readings and contract sets come after, in plain words. | 3 | High | M | [QuickBooks receipt review][qb-receipt], [Oyster agreement overview][oyster], [Mistral Document AI][mistral-docai] |
| 7 | **Show recent matters on home and let people drop files anywhere.** Show the three latest matters with their state ("2 facts to confirm"), add drag-and-drop, and list accepted file types on the attach button. | 1 | Medium | S | [Spellbook home][sb-home], [Spellbook attachment tooltip][sb-attach], [Claude home][claude-home] |
| 8 | **End the one-at-a-time fact check with a summary.** Show all answers grouped, with Edit per group and one "Looks Right" button. | 4 | Medium | S | [Origin review summary][origin-review], [Remote confirm details][remote-confirm] |
| 9 | **Invite team members by email with a role picker and a pending list.** Today colleagues paste a member ID. | 6 | Medium | M (backend) | [Juicebox team members][juicebox-team], [Whereby team invites][whereby-team] |
| 10 | **Keep a live test chat beside the agent builder at all times.** Add a status label (Draft · Saved · Published) and a Build/Test switch. | 6 | Medium | M | [StackAI agent builder][stackai], [Relevance AI builder][relevance], [Chatbase playground][chatbase] |

Next in line:

- A review table across documents for contract sets and professional bulk review ([Spellbook review table][sb-table]).
- Filters and a profile drawer in Find a Lawyer ([Care.com search][care-search], [Upwork profile and booking][upwork-consult]).
- Usage meters with a reset date on billing ([Attio billing][attio-billing]).

---

## 1. Home and New Chat Composer

**Recourse today**

- A centred column under the heading "What can I help you with?".
- One composer card: a textarea that grows, a paperclip, context chips and a round send button.
- Four starter prompts that fill the box but don't send.
- A "Get Started" checklist (n of 3).
- A sidebar with New Chat, a flat chat list and Find a Lawyer.
- Recent matters appear only as the line "pick up where you left off in Chats".
- There is no drag-and-drop anywhere in the app.

**What Recourse does well**

- The starters are written in a client's own words, not in legal jargon. The references use task verbs ("Edit documents", "Draft from precedent") that suit professionals but would scare a layperson.
- The "Private" chip and the jurisdiction chip show context in the composer itself. The warning tone on "Jurisdiction Not Confirmed" is a good idea that none of the references have.
- The page is calm and has one focus. It's close to [Claude's home][claude-home] in restraint, without [Spellbook's][sb-home] promotional banner and trial badge.

**What the references do better**

- **Task chips under the composer lead into real flows.** [Spellbook home][sb-home] has "Edit documents / Draft from precedent / Review table / Compare differences". Each opens a mode, not just a prefilled sentence. [Claude][claude-home] has category chips (Write, Learn, Code) that swap in a set of example prompts.
- **The attach control says what it accepts.** [Spellbook's attachment tooltip][sb-attach] lists the supported formats and notes which ones can be edited.
- **Saved prompts with fill-in fields.** In [Spellbook prompt templates][sb-prompt], bracketed fields such as "[Risk Areas]" are highlighted for the user to fill. This fits professionals who send the same instructions often.
- **Sign-in doesn't block trying the product.** On [Perplexity home][pplx-signin] the composer is usable and the sign-in card sits in a corner.
- **Setup lives in a small corner card**, not in the main column ([Perplexity setup card][pplx-setup]).

**Changes**

| Change | Impact | Effort |
|---|---|---|
| Show the 3 most recent matters under the composer. Each row has the title, last activity and one state ("2 facts to confirm", "A firm replied"). Keep the link to Chats for the rest. | Medium | S |
| Accept files dropped anywhere on home and in a chat, with a quiet overlay ("Drop to add to this matter"). Add a tooltip on the paperclip listing accepted types and the size limit. | Medium | S |
| Add 2 or 3 task chips that start a flow rather than fill text: "Check a Document", "Find a Lawyer", "Work Out a Deadline". Keep the plain-language starters as they are. | Medium | M |
| Add search to the chat list, and group it by Today / This Week / Earlier. | Medium | S |
| Give the sidebar a visible collapse button. Today it only collapses with ⌘\\. | Low | S |
| For professionals only, add saved prompts with fill-in fields. | Low | M |

---

## 2. Chat Answers, Sources and a Document Beside the Chat

**Recourse today**

- Agent answers read like a page, with Markdown and tables.
- Firm replies are marked with who produced them and how ("reviewed by a lawyer before sending").
- Under each answer, "N sources" expands into a numbered list. Sources come only from links in the answer text, and there are no markers inside the text.
- The inspector (Facts · Documents · Lawyers · Research · Activity) can stay open next to the chat. Research is a separate form inside it.
- There is no document viewer. AnchorViewer shows one quoted excerpt.

**What Recourse does well**

- Marking who wrote each reply is ahead of every reference. None of them tell you whether a human checked an answer.
- The inspector works fully from the keyboard and becomes a sheet on mobile.
- Readable answers and a sources control under each answer already match the [ChatGPT][chatgpt-sources] and [Perplexity][pplx-answer] patterns.

**What the references do better**

- **Citations sit inside the text.** [Spellbook][sb-section-cites] puts small chips such as "§1", "§4" and "Intro" after each bullet of a contract summary, pointing to the section of the uploaded document. [Gemini Notebook][gemini-nb] uses small numbers in the text that line up with a sources list you can tick. [Cohere][cohere-cites] lists citation chips under the answer.
- **Sources open in a side panel, not a dropdown.** [ChatGPT][chatgpt-sources] has a "Sources" button that opens a right-hand panel with an Activity / Sources switch. [Customer.io][cio-refs] shows a numbered references popover with links out.
- **The document is open next to the chat.** [Spellbook][sb-doc-beside] shows the contract in an editor on the right, with Editing / Reviewing / Viewing modes. The composer carries a "Focus on <file>" chip that sets what the next message is about. [Spellbook's files rail][sb-chat-files] keeps the matter's files listed on the right, and a Chat / Review Table switch sits under the composer.
- **Long research shows its progress.** [Le Chat][lechat-progress] shows a research card with a source count, a time estimate and Cancel.
- **Feedback after an answer is light.** [Perplexity][pplx-answer] shows optional reason chips ("Accurate", "Good sources", "Followed instructions"). [Spellbook][sb-feedback] has a single line, "How did Associate do?", with thumbs.

**Changes**

| Change | Impact | Effort |
|---|---|---|
| Show numbered citation markers inside answers. A marker links to its entry in "N sources". When the source is one of the client's documents, the marker opens the quoted excerpt (AnchorViewer) in the inspector's Documents tab. Style the markers as small neutral chips. Blue only shows on hover and focus, because they're links. | High | M |
| Add a document reading pane: a third column, resizable, that replaces the inspector while open. Show the document text with the cited passage highlighted. Open it from a citation, the Documents tab or a "View Quote" link. | High | L |
| Add a "Focus on <document>" chip to the composer, set by opening a document. It narrows the next question to that file. | Medium | S |
| Let research run from the chat: "Look into this" on an answer starts the Research flow with the question filled in. Show progress in the chat as a card with a source count and Cancel, rather than only in the inspector form. | Medium | M |
| After an answer, offer feedback as thumbs plus optional reason chips. | Low | S |

---

## 3. Document Review, Readings and Contract Sets

**Recourse today**

- Documents are attached through the composer.
- In the inspector's Documents tab, each document has a clear status pill (Safety Scan, Reading, Needs Your Check, Ready, and so on) and a sentence explaining it.
- From there it goes: confirm suggested points one by one, then create and confirm a "reading", then build a "contract set", then a "review scope", then start research. That is 5 or 6 separate confirmations, all inside a drawer about 20rem wide.
- ReviewScopePicker labels readings by raw ID ("Reading 3f9a1c2e", `ReviewScopePicker.tsx:180`).
- The empty Documents tab has no upload control.
- On the professional side, Bulk Review asks for comma-separated document IDs and a budget in cents (`LegalAgentsPhasesPanel.tsx`).

**What Recourse does well**

- The document statuses are among the clearest anywhere: every state has a reason, and a quote backs every extracted point.
- The insistence on confirming before anything is used is right for consumer legal help, and the references don't have it.

**What the references do better**

- **The document and the extracted fields sit side by side, with one save.** In [QuickBooks receipt review][qb-receipt] the file is on the left and "Review details" on the right, with "Save and next" to step to the next item. [Oyster][oyster] pairs a page viewer with an "Agreement overview" of extracted terms and a Pending status. [Mistral Document AI][mistral-docai] shows the PDF next to the extracted text, with a Configure / Review switch.
- **One table across many documents.** [Spellbook's review table][sb-table] has a row per file and a column per question ("What is the annual fee?", "Does it renew automatically?"), plus Add Question, Save Questions and Download. [Elicit][elicit] adds a score and reasons per row, and a details panel. [AirOps][airops-grid] shows filter, sort and export on a grid.
- **Key terms are highlighted in the document itself.** In [Bonsai's contract view][bonsai-contract], dates, amounts and parties are marked inline, with an overview panel showing status.
- **Agent edits come with an approval step.** [Cofounder][cofounder] shows the document on the left and the agent conversation on the right, with a "Changed file" card and a single "Looks good" to accept.

**Changes**

| Change | Impact | Effort |
|---|---|---|
| Open each document on a full-width review screen: the document text on the left with found points highlighted, and "What Your Agent Found" on the right. Each point gets Confirm / Reject, and there's one "Confirm All Points" plus "Next Document". The drawer keeps only the status list. | High | M |
| Collapse reading → contract set → scope into a step list with plain names: "Choose the Version to Rely On", "Group Related Documents", "Ask a Question". Add a one-line explanation under each, and show the next step only once the previous one is done. | High | M |
| Label readings and documents by name and view ("Lease, As Signed") everywhere. Remove raw IDs from client screens. | High | S |
| Add an upload drop zone to the empty Documents tab. | Medium | S |
| Add a review table for contract sets: rows are documents, columns are questions, and each cell links to its quote. Reuse it for professional Bulk Review, replacing the ID and cents form with a document picker and a money field. | Medium | L |

---

## 4. Fact Confirmation and Setup Checklist

**Recourse today**

- FactCheckCard sits above the composer and asks one fact at a time ("Is this right?"), with an n/N counter.
- It offers Yes / No / Not Sure, with number keys and ⌘↵.
- The Facts tab lists facts awaiting confirmation and confirmed facts, and lets you correct a confirmed one.
- "What My Agent Remembers" handles memory.
- A 3-step "Get Started" checklist can be dismissed, but only for this browser.

**What Recourse does well**

- Asking one fact at a time, with keyboard shortcuts and a counter, is faster than any reference's form.
- The message "Nothing is used or shared until you confirm" is consistent everywhere.
- The checklist ticks itself from what the person actually did, rather than asking them to tick it.

**What the references do better**

- **They finish on a summary.** [Origin][origin-review] ends a run of questions with "Everything looking good?", the answers grouped into sections with Edit on each, and one "Looks good" button. [Remote][remote-confirm] shows the same pattern as one card with a single Edit and Confirm.
- **Steps are grouped, and some are locked until earlier ones are done.** [Vanta's starter guide][vanta-guide] groups steps with "x of y complete" and locks steps that depend on earlier ones. It keeps overall progress pinned in the sidebar.
- **The current step can be done right there.** [Wix setup][wix-setup] expands the current step with its own input, strikes through done steps, and shows a progress bar.
- **Done steps keep their place.** [Apollo][apollo-steps] gives each step a Start / Finish / Completed button, so finished steps stay visible but quiet.
- **The guide removes itself when done.** [Outseta][outseta-guide] offers "Remove Setup from the sidebar" once everything is complete.

**Changes**

| Change | Impact | Effort |
|---|---|---|
| After the last fact in a run, show a summary card: facts grouped (People, Dates, Place, Money), Edit on each group, and one "Looks Right" button. Keep the one-at-a-time card as the way in. | Medium | S |
| Make the Facts tab the one home for facts. The card and document points link to it ("See all facts"). Show where each fact came from: "You wrote", "From Lease p.3". | Medium | M |
| Let each checklist step be done in place: confirming the place opens the jurisdiction buttons inside the checklist. Hide the checklist when it's complete, and store dismissal on the account rather than in the browser. | Low | S |
| Professionals: turn the builder's "Still Needed" into a grouped setup guide covering Account, Verification, First Agent, Team and Billing. Lock Publish behind Verification and say so. | Medium | M |

---

## 5. Finding and Contacting a Lawyer

**Recourse today**

- Find a Lawyer has one search box, "Suggest for" matter chips, and cards showing a Verified badge, a "Why it was suggested" checklist, practice areas and one CTA.
- There are no filters, sort, paging, profile page, pricing or booking.
- There are two ways to make contact:
  - The chat header's "Contact a Lawyer" picker, then an exact disclosure preview, then "Confirm and Send".
  - Inspector → Lawyers → four numbered steps: Conflict Check, Share Files, Direct Chat and Request a Consultation.
- The screening and consent steps show package hashes to clients.

**What Recourse does well**

- The disclosure preview is the strongest screen in the product. It splits facts into "Shared with firm" and "Kept private in vault", ticks nothing by default, explains what happens when you confirm, and says "Nothing was sent" when something changes. No reference comes close.
- Showing why each lawyer was suggested is better than the references' opaque ranking.

**What the references do better**

- **Filters are visible and removable.** [Care.com][care-search] has a filter column on the left and removable chips for active filters above the results. Its cards show a trust badge ("Background Checked"), a price and a single Contact button. [Polywork][polywork] uses a two-part search ("Looking for / Available for") and filter menus with their own search. [Semrush][semrush] has sort plus a filter column.
- **The profile opens without leaving the results.** In the [Upwork consultation flow][upwork-consult], the profile opens as a drawer over the results with Hire / Message / Book a Consultation. The booking panel shows duration and price options, the next free times, and "You can share details after checkout".
- **One stepper with a summary that stays put.** The [Selfridges appointment flow][selfridges-appt] has a 4-step bar (Service → Appointment → Your Details → Confirmation). The "Your appointment details" card stays on the right throughout, and consent checkboxes sit at the details step.
- **Questions route to the right person first.** The [Calendly routing flow][calendly-routing] asks a few questions, then shows matching times, then a plain confirmation card.

**Changes**

| Change | Impact | Effort |
|---|---|---|
| Make contacting a lawyer one stepper: Choose Who → Check for Conflicts → Choose What to Share → Your Question → Confirm. A summary card stays visible on the right (on mobile, at the bottom) with the lawyer, what's shared, what's private and what happens next. The header button and the Lawyers tab both open it at the right step. | High | M |
| Take hashes off client screens. Replace them with a plain line ("This exact package is what the firm receives") and keep the hash under "Technical Details". | High | S |
| Add filters to Find a Lawyer: area of law, place, language, and whether they offer a consultation. Show active filters as removable chips and show a result count. | Medium | M |
| Open a lawyer's profile as a drawer inside the app, with about, areas, places, how their AI agent works, whether a human reviews replies, and the same contact CTA. Link to the public `@handle` page from there. | Medium | M |
| If consultations become bookable, show duration, fee (or "Free first call") and the next free times on the card or in the drawer. | Medium | L |

Caution: star ratings and client testimonials for lawyers are restricted in many places. Treat them as out of scope until counsel has looked at it; this note is not legal advice. Reasons for a match and verification badges are safer trust signals.

---

## 6. Professional Side

**Recourse today**

- "Your Practice" has 8 tabs, and the same 8 items appear in the sidebar.
- The Inbox stacks four queues on one page: Held Assessments, then Drafts / Private Drafts / Conversations, then Screening, then Consultations.
- Inbox items have generic titles ("Draft response 1"). There is no search, filter, bulk action or assignment, and refreshing is manual.
- The approval detail is read-only, "sent exactly as shown", with a required reply type.
- Conversations has Take Over / Return to Assistant.
- The builder is a chat that proposes one field at a time, with Confirm / Discard, a "Live Draft" panel, "Run Simulation" and then Publish. Publishing is blocked until an operator verifies the account.
- Several screens take raw input:
  - Legal Agents asks for Profile ID and Matter ID.
  - LiveAgentControls has a "Delegation policy JSON" textarea.
  - SharedDocReader asks for a "64-character hex hash".
  - Team members are added by pasting a member ID (`ProfessionalBuilder.tsx:467`).
- Billing has quotes, invoices and settings.

**What Recourse does well**

- The approval step is honest: you approve exactly what will be sent, and the reply type is recorded.
- The builder only changes the draft when you confirm a change, which is safer than the references' free-form config forms.
- Handle availability is checked as you type and offers alternatives.

**What the references do better**

- **Inbox.**
  - [Intercom][intercom-compose] uses three panes: views with counts (Your Inbox 5, Mentions, Unassigned), then conversations, then the open conversation.
  - Its right-hand rail switches between Details and Copilot ([Intercom Copilot][intercom-copilot]).
  - AI drafts appear in the composer with Undo / Try Again ([Intercom draft][intercom-draft]).
  - The source an answer used opens in the rail ([Intercom source][intercom-source]).
- **Triage.** [Linear][linear-issue] shows "2 / 5" with up and down arrows so you can move through a list without going back, and keeps properties in a side panel. [Linear views][linear-views] group items by status and offer a filter menu and saved views.
- **Agent builder.**
  - [StackAI][stackai] keeps a live chat preview of the agent beside the config, with Share and Publish Agent at the top.
  - [Relevance AI][relevance] has a Build / Run switch, an "Unpublished" status and "Saved", plus an assistant you can ask to change the agent.
  - [Chatbase][chatbase] pairs config with a chat test area and shows "Trained · Last trained just now" and "Getting started 5/6".
  - [Gorgias][gorgias-test] tests the agent with "Actions disabled, no changes will be made to live data" and shows which sources the agent used.
- **Billing.** [Attio][attio-billing] shows seats and credits as usage bars with "Credits will reset on …", then billing details and invoices. [Browserbase][browserbase-billing] shows the current plan card with usage and the reset date. [Mural][mural-billing] puts each account detail on a row with its own action button.
- **Team.** [Juicebox][juicebox-team] invites by email with a role picker that describes each role, and has Your Team / Pending Invitations tabs with search. [Whereby][whereby-team] takes comma-separated emails and lists pending invitations with when each was sent.

**Changes**

| Change | Impact | Effort |
|---|---|---|
| Make the Inbox one list with views on the left: Needs Review, Held, Screening, Consultations, Private Drafts. Each view shows a count. Each item shows client or matter, reply type, waiting time and a "Held" or "Ready" mark. The detail pane gets previous/next and j/k, and the next item opens after Approve & Send. | High | M |
| Replace raw inputs with pickers: a matter picker (search by client and title), a document picker, a money field in pounds/dollars instead of cents, and a structured editor for the delegation policy with the JSON behind "Advanced". SharedDocReader should open from the inbox item with its package already filled in. | High | M |
| Invite team members by email with a role picker that describes each role, plus a Pending tab with Resend and Revoke. | Medium | M (backend) |
| Keep the builder's test chat open beside the draft at all times. Add a status label (Draft · Saved · Published v3) at the top next to Publish, and a Build / Test switch. Show "Test mode: nothing is sent to clients" in the test pane. | Medium | M |
| Drop the duplicated navigation: keep the practice items in the sidebar and remove the 8-tab row, or the other way round. | Medium | S |
| Billing: add a plan and usage card at the top (model usage against budget, with the reset date), then invoices. | Low | S |
| Refresh the Inbox and Conversations automatically, and show a quiet "Updated just now". | Medium | M |

---

## 7. Onboarding, Role Choice and Sign-In

**Recourse today**

- PublicLanding offers three path cards: Describe a Problem, Find a Lawyer, and Join as a Lawyer or Firm. It also shows "What is covered today".
- Choosing a path opens Clerk sign-in, styled with Recourse tokens, with a lead line that matches the path.
- After sign-in, Onboarding asks "How will you use Recourse?" with two radio cards. This is skipped if the role is already known.
- "Sign In" is the only label; there's no visible "Create Account".

**What Recourse does well**

- Choosing a path before signing in, and carrying it through `?start=`, matches the best reference pattern ([Upwork onboarding][upwork-onboarding] asks "Join as a client or freelancer" first).
- The Clerk card follows the light and dark themes and the serif headings, so it doesn't look like a third-party page.
- The role can be changed later from the sidebar.

**What the references do better**

- **You can switch path on the sign-up screen.** In the [Upwork onboarding flow][upwork-onboarding] the role cards are followed by a sign-up form with "Here to hire talent? Join as a Client" in the corner. It ends on a plain welcome with one next action ("Get started using AI" / "I'll do it without AI").
- **Personal questions can be skipped.** The [Docusign setup flow][docusign-setup] shows a progress bar on "Tell us about yourself" and offers Skip.
- **The email code arrives on the same page.** [Notion sign-in][notion-signin] puts the email and the code on one screen with "Resend in 18s", then other methods. New and returning users share one form.
- **You can try first and sign in later.** [Perplexity][pplx-signin] lets visitors use the home page and keeps sign-in in a small card.

**Changes**

| Change | Impact | Effort |
|---|---|---|
| Label the entry "Sign In or Create Account". Turn on Clerk's sign-up so new visitors aren't sent to a sign-in-only card. | Medium | S |
| Skip the post-sign-in role question when the landing path already decided it ("Describe a problem" means client). Ask only when the path was "Sign in". | Medium | S |
| On the sign-in screen, add one link to switch path ("Here as a lawyer? Join as a firm"). | Low | S |
| After a professional's first sign-in, land on the setup guide (see area 4), not straight in Agents where publishing is blocked. | Medium | M |
| Consider letting visitors type their problem on the landing page and sign in to send it, so the draft survives sign-in. | Medium | M |

---

## Guardrails for Using These Patterns

- Take structure, not looks. None of these changes needs another product's colours, illustrations, iconography or exact layout.
- Keep Recourse's rules:
  - Blue appears only on links, focus rings and citation markers when hovered or focused.
  - Status marks stay small green dots or ticks, never filled green buttons (several references use green primary buttons).
  - Labels and group headings use Title Case through `titleCase()`. Several references use uppercase overlines (Origin, Mural); don't copy them.
- Leave out the references' commercial noise: trial counters, upgrade buttons and promotional banners (Spellbook, Intercom, Hootsuite).
- Keep Recourse's consent-first rules wherever a pattern would weaken them. For example, "Confirm All Points" must still show every point before confirming, and a summary card must not pre-tick sharing.

---

## Reference Index

All references are web screens or flows on Mobbin, viewed for this report.

**Legal AI**
- [Spellbook home][sb-home] · [Spellbook prompt templates][sb-prompt] · [Spellbook workflow builder with legal sources picker][sb-workflow] · [Spellbook attachment tooltip][sb-attach]
- [Spellbook chat with files rail and priority table][sb-chat-files] · [Spellbook section citations][sb-section-cites] · [Spellbook answer feedback][sb-feedback]
- [Spellbook document beside chat][sb-doc-beside] · [Spellbook review table][sb-table]

**AI chat and research**
- [Claude home][claude-home] · [Perplexity home with sign-in card][pplx-signin] · [Perplexity answer feedback][pplx-answer] · [Perplexity setup card][pplx-setup]
- [ChatGPT sources panel][chatgpt-sources] · [Customer.io references popover][cio-refs] · [Gemini Notebook][gemini-nb] · [Cohere citations][cohere-cites] · [Le Chat research progress][lechat-progress]

**Documents**
- [Mistral Document AI][mistral-docai] · [Cofounder agent workspace][cofounder] · [AirOps grid][airops-grid] · [Oyster agreement overview][oyster] · [Elicit screening table][elicit] · [Bonsai contract][bonsai-contract] · [QuickBooks receipt review][qb-receipt]

**Confirmation and setup**
- [Origin review summary][origin-review] · [Remote confirm details][remote-confirm] · [Vanta starter guide][vanta-guide] · [Wix setup][wix-setup] · [Apollo next steps][apollo-steps] · [Outseta setup guide][outseta-guide]

**Directory and booking**
- [Care.com search][care-search] · [Polywork discover][polywork] · [Semrush agency directory][semrush]
- [Upwork consultation booking (flow)][upwork-consult] · [Calendly routing (flow)][calendly-routing] · [Selfridges appointment (flow)][selfridges-appt]

**Professional tools**
- [Intercom AI compose][intercom-compose] · [Intercom Copilot rail][intercom-copilot] · [Intercom draft][intercom-draft] · [Intercom source][intercom-source]
- [Linear issue][linear-issue] · [Linear views][linear-views]
- [StackAI][stackai] · [Chatbase][chatbase] · [Relevance AI][relevance] · [Gorgias agent test][gorgias-test]
- [Attio billing][attio-billing] · [Browserbase billing][browserbase-billing] · [Mural billing][mural-billing] · [Juicebox team][juicebox-team] · [Whereby team][whereby-team]

**Onboarding and sign-in**
- [Upwork client onboarding (flow)][upwork-onboarding] · [Docusign setup (flow)][docusign-setup] · [Notion sign-in][notion-signin]

[sb-home]: https://mobbin.com/screens/fb74af59-f599-499f-8082-439a3be42a13?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[sb-prompt]: https://mobbin.com/screens/f4e34d7f-3777-4f25-ad43-1a79f6126715?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[sb-workflow]: https://mobbin.com/screens/f0168b36-44ec-4602-85ec-4486b7d98d18?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[sb-chat-files]: https://mobbin.com/screens/eec79944-349d-489d-b860-4e4e111ba5c5?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[sb-attach]: https://mobbin.com/screens/ecff945f-a579-4755-be59-0ac18c405437?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[sb-feedback]: https://mobbin.com/screens/eac12edd-d67b-4822-8e2b-52a49f91090e?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[sb-section-cites]: https://mobbin.com/screens/e65de0b0-20cc-4157-873b-98bcb4d30155?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[sb-table]: https://mobbin.com/screens/dc8420e8-0344-44fc-8b8f-5934b168df17?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[sb-doc-beside]: https://mobbin.com/screens/7d6cb2f0-92cf-4134-bedd-131819e9cce3?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[claude-home]: https://mobbin.com/screens/d72b17b4-df91-4813-8e5d-a04d20041570?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[pplx-signin]: https://mobbin.com/screens/fa617be8-24d4-49d5-88e0-94b67f876530?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[pplx-answer]: https://mobbin.com/screens/f1f7b09b-6fad-49fe-9eb5-032b808f6188?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[pplx-setup]: https://mobbin.com/screens/f0f951ef-0489-4a6c-9ce7-008c1c7897d8?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[chatgpt-sources]: https://mobbin.com/screens/73833b79-1dd5-4354-8fc4-a2e99c33a75e?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[cio-refs]: https://mobbin.com/screens/fafcbfb9-fa85-4b4d-b17f-54df962305b5?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[gemini-nb]: https://mobbin.com/screens/b102da47-7fa9-4356-8b85-493a5eab06e7?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[cohere-cites]: https://mobbin.com/screens/a51418f9-3eb4-470b-98cf-eebb757aa0c7?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[lechat-progress]: https://mobbin.com/screens/181ce284-3dcd-4d44-bb1f-368d2e5db997?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[gorgias-test]: https://mobbin.com/screens/e077aad0-3aaa-4244-8c91-452d0f9e7b5f?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[mistral-docai]: https://mobbin.com/screens/9d1334ff-fc93-4b2a-99b3-f16e2deedd10?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[cofounder]: https://mobbin.com/screens/13d31a12-c7ac-41cc-86f3-2f65f74f0d8f?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[airops-grid]: https://mobbin.com/screens/0492afed-7266-49a8-bc0d-affeba90a192?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[oyster]: https://mobbin.com/screens/605c9d4a-55a3-4c15-8d85-cffb896fc765?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[elicit]: https://mobbin.com/screens/3d83dbd2-97b0-4f7b-9d17-73444887ab23?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[bonsai-contract]: https://mobbin.com/screens/2b677a50-b198-414c-8364-87a1a3d55c4e?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[qb-receipt]: https://mobbin.com/screens/13555932-4086-4811-a214-0deccbce373d?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[origin-review]: https://mobbin.com/screens/95476fd1-4c8f-4665-84d1-eee50af182f5?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[remote-confirm]: https://mobbin.com/screens/81b5d0de-2599-41e4-b353-d10877f55dd8?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[vanta-guide]: https://mobbin.com/screens/d6c8a960-3253-4ca4-b4aa-06e902fa0e4e?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[wix-setup]: https://mobbin.com/screens/9751a188-074e-4bfe-8ba5-dd65cf6d31a2?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[apollo-steps]: https://mobbin.com/screens/09da790a-fc80-4bd0-b0cf-0bc5fcedc394?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[outseta-guide]: https://mobbin.com/screens/b1bcf27d-e787-4a4d-81f7-a1ec5515f5fe?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[care-search]: https://mobbin.com/screens/594fbda3-a2c5-4401-a267-7c19f3635acc?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[polywork]: https://mobbin.com/screens/16e42ada-3c4d-44b2-bbcc-243323cd545b?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[semrush]: https://mobbin.com/screens/9d9d1461-4626-4863-9248-0ceedf542a13?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[upwork-consult]: https://mobbin.com/flows/1b574d3c-52a4-4d68-9ab9-6e92b0c392b3?tab=screens&utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[calendly-routing]: https://mobbin.com/flows/867f492f-df9c-4b83-8add-1b5a21a55321?tab=screens&utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[selfridges-appt]: https://mobbin.com/flows/e5cf516c-6b42-4bb9-b0c2-291623dc0124?tab=screens&utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[intercom-compose]: https://mobbin.com/screens/f34aac0a-8fef-401c-bad6-ee5d584c2d3f?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[intercom-copilot]: https://mobbin.com/screens/1f4d5201-afdf-47ac-8477-6a1f87853233?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[intercom-draft]: https://mobbin.com/screens/263e8cd0-fe59-4845-b7db-b0b6e957d292?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[intercom-source]: https://mobbin.com/screens/80784ca7-28c5-4282-80cf-26ac4909431a?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[linear-issue]: https://mobbin.com/screens/f00cc4fb-4083-43fc-a0fb-703a6c4ef771?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[linear-views]: https://mobbin.com/screens/ed670cda-0527-4716-a1a6-0159f12c4f42?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[stackai]: https://mobbin.com/screens/e0fa1228-6502-475f-b782-b22e9179affa?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[chatbase]: https://mobbin.com/screens/1e3114ac-3597-48f8-bf65-0c25d4bf3dc6?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[relevance]: https://mobbin.com/screens/1535db60-c42f-49db-ba16-0fd90147067c?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[attio-billing]: https://mobbin.com/screens/b61ed5a1-0a58-4744-8bab-277a6564ef7e?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[browserbase-billing]: https://mobbin.com/screens/e53c8b1d-85e9-4bde-a820-97da8cbf0720?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[mural-billing]: https://mobbin.com/screens/01cb0390-d5d3-4cf3-86a6-03f91f2c51c3?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[juicebox-team]: https://mobbin.com/screens/3de7ed7e-4b6c-4254-a43a-a4ca51f3038d?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[whereby-team]: https://mobbin.com/screens/4ee140d6-dd6e-4cfd-8995-51d4f87decf6?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[upwork-onboarding]: https://mobbin.com/flows/bd62dee2-f755-4140-b70c-61e0f313f981?tab=screens&utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[docusign-setup]: https://mobbin.com/flows/5e37f533-5969-409a-8c04-e2fa7350d880?tab=screens&utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
[notion-signin]: https://mobbin.com/screens/ef4aba01-ca49-4180-9ef3-96c3fc6be970?utm_source=claude&utm_medium=ai-assistant&utm_source_platform=mcp
