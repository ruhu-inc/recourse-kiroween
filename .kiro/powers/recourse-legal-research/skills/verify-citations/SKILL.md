---
name: verify-citations
description: Check every citation and quotation in a Recourse research answer, fixture, prompt or spec against Open Alvary, and give each one a status.
---

# Verify citations

1. List every citation and quotation in the input, with its location (file and line, or message).
2. For each, resolve it with `resolve_citation` (or `search_catalogue` when the citation is informal).
3. Call `get_relationships` and `check_currentness` on each resolved provision.
4. For each quotation, fetch the text with `retrieve_evidence` and compare it word for word.
5. Give each item exactly one status:
   - **verified**: resolved, current, and any quotation matches;
   - **verified with qualification**: resolved and matches, but with a currentness or rights note;
   - **not current**: amended, repealed or replaced (give the date and the replacement);
   - **quotation differs**: show both texts;
   - **not held**: Open Alvary does not hold it (never "does not exist");
   - **could not check**: the tool failed or the plan does not cover the jurisdiction.
6. End with a table of all items and statuses. Do not fix anything unless asked.
