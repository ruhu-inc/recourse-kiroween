// The open chat's title, renamed in place (manual test A9). The name is the
// person's own: it is never sent to a lawyer and changes nothing that was
// shared. Enter saves, Escape puts the old name back; an empty name goes back
// to naming the chat from its topic or first message.
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Pencil } from "lucide-react";
import { useT } from "../i18n/i18n";
import { friendlyError } from "../lib/errors";
import { chatTitleMax } from "../lib/chatTitle";

export function ChatTitle({ title, chosen, onRename }: {
  // What the chat is called now.
  title: string;
  // The name the person gave it, when they gave one.
  chosen?: string | null;
  // Saves a new name; absent when the chat can't be renamed (a guest chat).
  onRename?: (name: string) => Promise<void>;
}) {
  const t = useT();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const field = useRef<HTMLInputElement | null>(null);
  const pencil = useRef<HTMLButtonElement | null>(null);
  // Set while saving or once closed, so a blur from disabling or removing the
  // field doesn't save a second time, or save after Escape.
  const settled = useRef(false);

  useEffect(() => {
    if (editing) { field.current?.focus(); field.current?.select(); }
  }, [editing]);

  function stop() {
    settled.current = true;
    setEditing(false);
    setError("");
    // Focus goes back to the pencil once it is shown again.
    setTimeout(() => pencil.current?.focus(), 0);
  }

  async function save(e?: FormEvent) {
    e?.preventDefault();
    if (!onRename || settled.current) return;
    const next = value.trim();
    if (next === (chosen ?? "") || (!chosen && next === title)) { stop(); return; }
    settled.current = true;
    setBusy(true); setError("");
    try {
      await onRename(next);
      stop();
    } catch (err) {
      settled.current = false;
      setError(friendlyError(err));
    } finally {
      setBusy(false);
    }
  }

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); stop(); }
  }

  if (editing) {
    return (
      <form className="chat-title-form" onSubmit={(e) => void save(e)}>
        <label className="sr-only" htmlFor="chat-title-input">{t("matters.renameLabel")}</label>
        <input id="chat-title-input" ref={field} className="chat-title-input" value={value} maxLength={chatTitleMax}
          disabled={busy} autoComplete="off" onChange={(e) => setValue(e.target.value)} onKeyDown={onKeyDown}
          onBlur={() => { if (!error) void save(); }}
          aria-invalid={error ? true : undefined} aria-describedby={error ? "chat-title-error" : undefined} />
        {error && <p id="chat-title-error" className="chat-title-error" role="alert">{error}</p>}
      </form>
    );
  }

  return (
    <div className="chat-title-row">
      <h1 className="chat-title" title={title}>{title}</h1>
      {onRename && <button ref={pencil} type="button" className="icon-btn chat-title-edit"
        aria-label={t("matters.rename")} title={t("matters.rename")}
        onClick={() => { settled.current = false; setValue(chosen ?? title); setError(""); setEditing(true); }}>
        <Pencil size={14} aria-hidden="true" />
      </button>}
    </div>
  );
}
