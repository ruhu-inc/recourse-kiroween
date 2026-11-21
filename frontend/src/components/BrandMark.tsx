// The Recourse mark, "Turning r": one heavy stroke forms a lowercase r whose
// arm turns toward a person (the dot). Recourse is someone to turn to.
// Drawn in brand clay (--color-brand), which is identity only: never an action
// or a status colour. The same glyph, white on a clay tile, is public/favicon.svg.
export function BrandMark({ wordmark = true }: { wordmark?: boolean }) {
  return (
    <span className="brand">
      <svg className="brand-mark" viewBox="0 0 24 24" width="28" height="28" aria-hidden="true">
        <path d="M5.7 19.25v-7.5a6.5 6.5 0 0 1 6.5-6.5" fill="none" stroke="currentColor"
          strokeWidth="4.4" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx="17.8" cy="5.25" r="2.7" fill="currentColor" />
      </svg>
      {wordmark && <span className="brand-name">Recourse</span>}
    </span>
  );
}
