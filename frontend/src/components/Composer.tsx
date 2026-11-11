// The message box used everywhere a person talks to an agent: a growing text
// field, an optional attach button for documents, and a send button. Enter
// sends; Shift+Enter starts a new line; nothing is sent mid-composition (IMEs).
import { useEffect, useId, useRef, type ReactNode } from "react";
import { ArrowUp, Paperclip } from "lucide-react";

export function Composer({
  value, onChange, onSend, onAttach, accept, disabled = false, sendDisabled = false,
  placeholder, label, hint, footer, autoFocus = false, size = "md", maxLength,
}: {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  // When given, an attach button opens the file picker and passes the files on.
  onAttach?: (files: File[]) => void;
  accept?: string;
  disabled?: boolean;
  sendDisabled?: boolean;
  placeholder: string;
  label: string;
  hint?: ReactNode;
  // Extra controls under the field, beside the hint (a budget, a topic picker).
  footer?: ReactNode;
  autoFocus?: boolean;
  size?: "md" | "lg";
  maxLength?: number;
}) {
  const field = useRef<HTMLTextAreaElement | null>(null);
  const picker = useRef<HTMLInputElement | null>(null);
  const hintId = useId();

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
        {onAttach && <>
          <button type="button" className="composer-attach" aria-label="Attach a document"
            title="Attach a contract, letter or photo of a document" disabled={disabled}
            onClick={() => picker.current?.click()}>
            <Paperclip size={18} aria-hidden="true" />
          </button>
          <input ref={picker} type="file" accept={accept} multiple hidden tabIndex={-1}
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              e.target.value = "";
              if (files.length) onAttach(files);
            }} />
        </>}
        <textarea
          ref={field}
          className="composer-input"
          rows={1}
          value={value}
          maxLength={maxLength}
          aria-label={label}
          aria-describedby={hint ? hintId : undefined}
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
        <button type="button" className="primary composer-send" aria-label="Send"
          disabled={!canSend} onClick={onSend}>
          <ArrowUp size={18} strokeWidth={2.25} aria-hidden="true" />
        </button>
      </div>
      {(hint || footer) && <div className="composer-foot">
        {hint && <p id={hintId} className="composer-hint">{hint}</p>}
        {footer}
      </div>}
    </div>
  );
}
