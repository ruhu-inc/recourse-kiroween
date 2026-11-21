import type { ReactNode } from "react";

// The header every top-level page uses: a serif title, one sentence on what the
// page is for, and the page's own actions (usually Refresh) on the right.
// Sections inside a page use `.console-step` with `.console-step-head` instead.
export function PageHeader({ title, icon, children, actions }: {
  title: string;
  icon?: ReactNode;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="page-header">
      <div className="page-header-text">
        <h1>{icon && <span className="page-header-icon" aria-hidden="true">{icon}</span>}{title}</h1>
        {children && <p className="page-header-lede">{children}</p>}
      </div>
      {actions && <div className="page-header-actions">{actions}</div>}
    </header>
  );
}
