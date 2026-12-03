import { Component, type ErrorInfo, type ReactNode } from "react";
import { t } from "../i18n/i18n";

// Catches a render error anywhere below it, so one broken screen shows a way
// back instead of a blank page. Nothing about the error is shown to the person.
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  componentDidCatch(error: unknown, info: ErrorInfo): void {
    console.error("Render error", error, info.componentStack);
  }

  render(): ReactNode {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="app app-single">
        <div className="empty-state" role="alert">
          <h1>{t("errors.crashTitle")}</h1>
          <p>{t("errors.crashBody")}</p>
          <button type="button" className="primary" onClick={() => window.location.reload()}>
            {t("errors.reload")}
          </button>
        </div>
      </div>
    );
  }
}
