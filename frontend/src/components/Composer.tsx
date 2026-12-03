// The message box used everywhere a person talks to an agent: one card holding
// a growing text field and, under it, a toolbar with an optional attach button,
// optional context chips (what the agent will apply, who can see the chat) and
// the send button. Enter sends; Shift+Enter starts a new line; nothing is sent
// mid-composition (IMEs).
import { useEffect, useId, useRef, type ReactNode } from "react";
import { ArrowUp, Paperclip } from "lucide-react";
import { useT } from "../i18n/i18n";

// A quiet label inside the composer saying what applies to this message,
// e.g. the jurisdiction or who can see the chat. With onClick it is a button
// that leads to fixing what it says (a jurisdiction not yet confirmed).
export function ComposerChip({ icon, children, title, tone, onClick }: {
  icon?: ReactNode; children: ReactNode; title?: string; tone?: "warning"; onClick?: () => void;
}) {
  const className = tone ? `composer-chip composer-chip-${tone}` : "composer-chip";
  if (onClick) {
    return <button type="button" className={`${className} composer-chip-action`} title={title} onClick={onClick}>
      {icon}{children}
    </button>;
  }
  return <span className={className} title={title}>
    {icon}{children}
  </span>;
}

export function Composer({
  value, onChange, onSend, onAttach, accept, attachHint, disabled = false, sendDisabled = false,
  placeholder, label, hint, footer, tools, autoFocus = false, size = "md", maxLength,
}: {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  // When given, an attach button opens the file picker and passes the files on.
  onAttach?: (files: File[]) => void;
  accept?: string;
  // What the attach button takes, shown on hover and read with the button
  // ("PDF, Word (.docx), PNG or JPEG, up to 20 MB each").
  attachHint?: string;
  disabled?: boolean;
  sendDisabled?: boolean;
  placeholder: string;
  label: string;
  hint?: ReactNode;
  // Extra controls under the field, beside the hint (a budget, a topic picker).
  footer?: ReactNode;
  // Context chips inside the box, between attach and send.
  tools?: ReactNode;
  autoFocus?: boolean;
  size?: "md" | "lg";
  maxLength?: number;
}) {
  const t = useT();
  const field = useRef<HTMLTextAreaElement | null>(null);
  const picker = useRef<HTMLInputElement | null>(null);
  const hintId = useId();
  const keysId = useId();
  const attachId = useId();

  // Browsers without `field-sizing: content` grow the field here instead.
  useEffect(() => {
    const el = field.current;
    if (!el || (typeof CSS !== "undefined" && CSS.supports?.("field-sizing", "content"))) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [value]);

  useEffect(() => {
    if (autoFocus && !disabled) field.current?.focus();
  }, [autoFocus, disabled]);

  const canSend = !disabled && !sendDisabled && value.trim().length > 0;
  return (
    <div className={`composer-box composer-${size}`}>
      <div className="composer-field">
        <textarea
          ref={field}
          className="composer-input"
          rows={1}
          dir="auto"
          value={value}
          maxLength={maxLength}
          aria-label={label}
          aria-describedby={hint ? `${keysId} ${hintId}` : keysId}
          disabled={disabled}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              if (canSend) onSend();
            }
          }}
        />
        <span id={keysId} className="sr-only">{t("composer.keys")}</span>
        <div className="composer-toolbar">
          {onAttach && <>
            <button type="button" className="composer-attach" aria-label={t("composer.attach")}
              aria-describedby={attachHint ? attachId : undefined}
              title={attachHint ? t("composer.attachWithHint", { hint: attachHint }) : t("composer.attachDefault")}
              disabled={disabled} onClick={() => picker.current?.click()}>
              <Paperclip size={17} aria-hidden="true" />
            </button>
            {attachHint && <span id={attachId} className="sr-only">{attachHint}</span>}
            <input ref={picker} type="file" accept={accept} multiple hidden tabIndex={-1}
              onChange={(e) => {
                const files = Array.from(e.target.files ?? []);
                e.target.value = "";
                if (files.length) onAttach(files);
              }} />
          </>}
          {tools && <div className="composer-tools">{tools}</div>}
          <button type="button" className="primary composer-send" aria-label={t("composer.send")}
            title={t("composer.sendWithKey")} disabled={!canSend} onClick={() => onSend()}>
            <ArrowUp size={18} strokeWidth={2.25} aria-hidden="true" />
          </button>
        </div>
      </div>
      {(hint || footer) && <div className="composer-foot">
        {hint && <p id={hintId} className="composer-hint">{hint}</p>}
        {footer}
      </div>}
    </div>
  );
}
