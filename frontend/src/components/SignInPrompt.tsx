// Asks a visitor to sign in, saying why. Shown in the chat when the free
// replies are used up, or as a dialog when they try something that needs an
// account. Nothing they typed is lost: the chat moves into the account.
import { useEffect, useRef, type KeyboardEvent } from "react";
import { Lock, X } from "lucide-react";
import { signInMessage, type SignInReason } from "../lib/guestContext";
import { useT } from "../i18n/i18n";

// One button: the sign-in dialog also lets someone new create an account.
export function SignInCard({ reason, onSignIn }: {
  reason: SignInReason;
  onSignIn: () => void;
}) {
  const t = useT();
  const { title, body } = signInMessage(reason);
  return (
    <section className="signin-card" aria-label={title}>
      <span className="signin-card-icon" aria-hidden="true"><Lock size={18} /></span>
      <div className="signin-card-text">
        <h2>{title}</h2>
        <p>{body}</p>
      </div>
      <button type="button" className="primary" onClick={onSignIn}>{t("common.signIn")}</button>
    </section>
  );
}

export function SignInDialog({ reason, onSignIn, onClose }: {
  reason: SignInReason;
  onSignIn: () => void;
  onClose: () => void;
}) {
  const t = useT();
  const panel = useRef<HTMLDivElement | null>(null);
  const { title, body } = signInMessage(reason);

  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    panel.current?.querySelector<HTMLElement>(".primary")?.focus();
    return () => opener?.focus?.();
  }, []);

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === "Escape") { e.preventDefault(); onClose(); return; }
    if (e.key !== "Tab" || !panel.current) return;
    const focusable = Array.from(panel.current.querySelectorAll<HTMLElement>("button"));
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }

  return <>
    <div className="look-backdrop" aria-hidden="true" onClick={onClose} />
    <div className="look-dialog signin-dialog" role="dialog" aria-modal="true" aria-labelledby="signin-dialog-title"
      ref={panel} onKeyDown={onKeyDown}>
      <header className="look-head">
        <h2 id="signin-dialog-title">{title}</h2>
        <button type="button" className="icon-btn dialog-close" aria-label={t("common.close")} onClick={onClose}>
          <X size={18} aria-hidden="true" />
        </button>
      </header>
      <p className="look-lede">{body} {t("signIn.newHere")}</p>
      <button type="button" className="primary" onClick={onSignIn}>{t("common.signIn")}</button>
    </div>
  </>;
}
