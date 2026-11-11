import type { ReactNode } from "react";

// A quiet, centred message for a list with nothing in it yet.
export function EmptyState({ icon, title, children }: {
  icon?: ReactNode; title: string; children?: ReactNode;
}) {
  return (
    <div className="empty-panel">
      {icon && <span className="empty-panel-icon" aria-hidden="true">{icon}</span>}
      <p className="empty-panel-title">{title}</p>
      {children && <div className="empty-panel-text">{children}</div>}
    </div>
  );
}
