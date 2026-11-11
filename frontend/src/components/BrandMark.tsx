// The Recourse mark: a returning arrow (turning back for help) in a rounded
// square, beside the serif wordmark. The same glyph is public/favicon.svg.
export function BrandMark({ wordmark = true }: { wordmark?: boolean }) {
  return (
    <span className="brand">
      <svg className="brand-mark" viewBox="0 0 24 24" width="28" height="28" aria-hidden="true">
        <rect width="24" height="24" rx="6.5" fill="currentColor" />
        <path d="M8.5 8.25h6a3.75 3.75 0 0 1 0 7.5H9.75M11 5.75l-2.5 2.5 2.5 2.5"
          fill="none" stroke="var(--color-on-primary)" strokeWidth="1.9"
          strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      {wordmark && <span className="brand-name">Recourse</span>}
    </span>
  );
}
