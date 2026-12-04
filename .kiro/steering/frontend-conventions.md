---
inclusion: fileMatch
fileMatchPattern: "{frontend,mobile,packages}/**/*.{ts,tsx,css}"
---

# Frontend conventions

Full rules are in `docs/design-system.md`. These are the ones most often missed.

1. **Title Case, never all caps.** Labels, buttons, tabs and group headings use Title Case through `titleCase()` from `frontend/src/lib/titleCase.ts` (which leaves other languages' capitalisation alone). Do not use `text-transform: uppercase` or uppercase overlines.
2. **Monochrome.** The palette is greys and near-black, after ElevenLabs: white pages, a `#fafafa` sidebar, black primary actions. Colour is only for state (errors, warnings, success, focus). Do not add brand accents or per-item colours. The logo is the only orange.
3. **Tokens, not values.** Use the CSS variables from `frontend/src/design/tokens.css`. Do not hard-code colours or spacing.
4. **Every string goes through the catalogue.** Add text to `frontend/src/i18n/messages/en.ts` and the other four languages (French, Portuguese, Arabic, Swahili). Arabic is right to left; check layout with `dir="rtl"`.
5. **Sources are server sources.** In chat, show only sources the server returned for that reply. Never render a link the model wrote as a source.
