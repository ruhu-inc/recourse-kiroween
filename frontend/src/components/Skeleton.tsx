// Placeholder outlines shown while content loads, shaped like what is coming.
// Screen readers hear the label once; the shapes are hidden from them.
export function Skeleton({ label, variant = "lines", count = 3 }: {
  label: string;
  variant?: "lines" | "cards" | "messages" | "page" | "shell";
  count?: number;
}) {
  const rows = Array.from({ length: count }, (_, i) => i);
  return (
    <div className={`skeleton skeleton-${variant}`} role="status">
      <span className="sr-only">{label}</span>
      <div aria-hidden="true">
        {variant === "lines" && rows.map((i) => <span key={i} className="skeleton-bar" style={{ width: `${92 - i * 14}%` }} />)}
        {variant === "cards" && rows.map((i) => (
          <span key={i} className="skeleton-card">
            <span className="skeleton-bar" style={{ width: "55%" }} />
            <span className="skeleton-bar skeleton-bar-sm" style={{ width: "30%" }} />
          </span>
        ))}
        {variant === "messages" && rows.map((i) => (
          <span key={i} className={i % 2 ? "skeleton-msg skeleton-msg-end" : "skeleton-msg"}>
            {i % 2 ? null : <span className="skeleton-avatar" />}
            <span className="skeleton-bubble" style={{ width: `${i % 2 ? 46 : 64}%` }} />
          </span>
        ))}
        {variant === "shell" && <>
          {/* The app's own layout: sidebar, then a chat with a few messages. */}
          <span className="skeleton-shell-side">
            <span className="skeleton-bar skeleton-bar-lg" style={{ width: "60%" }} />
            <span className="skeleton-card skeleton-shell-button" />
            {[70, 55, 62, 48, 58].map((w) => <span key={w} className="skeleton-bar" style={{ width: `${w}%` }} />)}
          </span>
          <span className="skeleton-shell-main">
            <span className="skeleton-bar skeleton-bar-lg" style={{ width: "35%" }} />
            {[64, 46, 58].map((w, i) => (
              <span key={w} className={i % 2 ? "skeleton-msg skeleton-msg-end" : "skeleton-msg"}>
                {i % 2 ? null : <span className="skeleton-avatar" />}
                <span className="skeleton-bubble" style={{ width: `${w}%` }} />
              </span>
            ))}
          </span>
        </>}
        {variant === "page" && <>
          <span className="skeleton-bar skeleton-bar-lg" style={{ width: "40%" }} />
          <span className="skeleton-bar" style={{ width: "70%" }} />
          <span className="skeleton-card" />
          <span className="skeleton-card" />
        </>}
      </div>
    </div>
  );
}
