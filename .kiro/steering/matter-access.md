---
inclusion: fileMatch
fileMatchPattern: "backend/app/{api,services}/**/*.py"
---

# Matter access

These rules apply to every route and service function that reads or changes something belonging to a matter. They come from the 2026-12-04 review, which found a verified lawyer could restrict, withdraw (and so erase) or verify sources on any client's matter.

## Rules

1. **A verified profile is not access.** Being a verified lawyer only says who someone is. It never gives access to a matter. Every function that takes a `matter_id`, or loads a row that belongs to a matter, must check the caller's relation to that matter: the owner, or a professional with a recorded, current relation (for example, the submitter or verifier of that exact source, or a recipient under a live mandate).
2. **The caller comes from the token.** Take the acting person only from the verified sign-in token (`actor_user_id` from the auth dependency). Never trust `actor_type`, `caller_is_legal_agent`, an `X-Agent-Id` header or any other field the request sends about who is calling.
3. **Not found and not yours look the same.** A refused caller gets the same 404 as a request for an id that does not exist (identity-and-organisations Requirement 21). Do not leak whether a guessed id, fact or string exists.
4. **A refusal changes nothing.** Check access before any write. A refused call must leave state, revision and text exactly as they were.
5. **Never `or prof is not None`.** A permission check that ends with a bare "is a verified professional" clause lets every professional through. Combine the professional check with the relation check using `and`.
6. **Prove it with a property test.** For each new matter-scoped write, add a Hypothesis property over the possible callers (owner, related professional, unrelated verified professional, unverified user, another client) asserting success exactly for the allowed set. The model is `backend/tests/test_lawyer_source_withdraw_property.py`.

## Open question

Which professional may create or verify a lawyer-added source on a matter is still open (legal-research requirements, open item 9). Until it is decided, do not widen access in `create_candidate` or `verify_version`; ask the owner.
