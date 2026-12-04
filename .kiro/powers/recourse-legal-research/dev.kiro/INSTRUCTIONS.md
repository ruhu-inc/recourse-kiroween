# Recourse Legal Research

Use this power whenever work in Recourse touches legal search, research answers, citations, quotations or the Open Alvary adapter (`backend/app/legal/open_alvary/`, `backend/app/research/`).

It gives Kiro two things:

1. **The Open Alvary MCP server**, a read-only catalogue of African statutes, regulations, treaties and case law. It is the same source Recourse's legal search uses in production, so Kiro can check what the app will actually find.
2. **The research rules** in `steering/legal-research.md` and the `verify-citations` skill, so code, fixtures, prompts and tests follow the same standards the product promises its users.

Start with `get_coverage` to see which jurisdictions are held, then `search_catalogue` or `resolve_citation`.
