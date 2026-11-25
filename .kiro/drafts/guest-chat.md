# Guest Chat: Try Recourse Before Signing In

Draft, 2026-11-25. Status: in progress on branch `guest-chat`.

## Why

The signed-out page read like a marketing page: three feature cards, a long
description and a coverage panel. Comparable assistants (ChatGPT, Claude,
Perplexity) open on one question and a composer, and only ask people to sign in
once they have seen real help. Recourse now does the same. Marketing content
moves to the marketing site at `getrecourse.tech`; the product lives at
`app.getrecourse.tech`.

## What a visitor gets

1. The home is one question ("What's going on?"), the composer and a few example
   problems. No sign-in is needed to type or send.
2. The first message starts a guest session. The visitor's personal agent
   answers as it would for an account, for a small number of free replies
   (`GUEST_FREE_REPLIES`, default 3).
3. Sign-in is asked for, in the chat, only when:
   - the free replies are used up;
   - the visitor tries something that needs an account: attaching documents,
     contacting or sharing with a lawyer, memory, chat settings, the lawyer
     directory, notifications, usage, or anything on the professional side;
   - the visitor chooses "Save this chat".
4. After signing in, the guest chat moves into the account and stays open.
   - A new account adopts the guest's data as it is.
   - An existing account that already has data cannot be merged safely, so the
     guest chat is not moved: the visitor's own messages are put back in the
     composer of a new chat, and the guest data is deleted on schedule.
5. Unclaimed guest data is deleted after `GUEST_RETENTION_HOURS` (default 24).

## Safety and limits

- Guests are deny-by-default: the API allows a guest token only on an explicit
  list of chat endpoints and answers everything else with
  `403 sign_in_required`.
- Guest sessions per network (hashed IP) per day are capped
  (`GUEST_SESSIONS_PER_IP_PER_DAY`, default 5), as are all guest sessions per day
  (`GUEST_SESSIONS_PER_DAY`, default 2000). Model and message budgets apply to
  guests as to any user.
- Guest tokens are signed by the API (`GUEST_TOKEN_SECRET`, HS256, `kid`
  `guest`), last `GUEST_RETENTION_HOURS`, and are never accepted when the secret
  is empty. Guest mode is off unless `GUEST_CHAT_ENABLED=true`.
- The home tells visitors that Recourse prepares and is not a lawyer, and that
  by messaging they agree to the Terms and Privacy Policy.

## API contract

| Method and path | Who | Result |
|---|---|---|
| `POST /v1/guest/sessions` | anyone (no token) | `201 {token, expires_at, free_replies}`; `429 guest_limit_reached` when a cap is hit; `404` when guest chat is off |
| Allowed for guests | guest token | `GET /v1/account`, `GET /v1/my-agent`, `GET /v1/coverage`, `GET /v1/guest/status`, `POST`/`GET /v1/inquiries`, `GET /v1/inquiries/{id}/summary`, `/timeline`, `/requests`, `/requests/{rid}`, `POST /v1/inquiries/{id}/messages`, `PATCH /v1/inquiries/{id}`, `POST /v1/facts/{id}/confirm`, `/reject`, `PATCH /v1/facts/{id}` |
| Anything else | guest token | `403 {code: "sign_in_required", reason: "account_needed"}` |
| `POST /v1/inquiries/{id}/messages` | guest over allowance | `403 {code: "sign_in_required", reason: "free_replies_used"}` |
| `GET /v1/guest/status` | guest token | `{free_replies, replies_used, expires_at}` |
| `POST /v1/guest/claim` | signed-in account | body `{token}`; `200 {outcome: "adopted", matter_ids}` or `409 {code: "guest_not_claimable", reason: "account_has_data"}`; an expired or unknown token is `410 guest_expired` |
