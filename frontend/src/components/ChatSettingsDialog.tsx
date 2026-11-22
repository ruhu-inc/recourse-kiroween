// Chat settings: actions on the whole chat (export a copy, long-term memory,
// delete), opened from the chat header. A modal dialog: focus moves in, stays
// inside, returns to the opener on close, and Escape closes it.
import { useEffect, useRef, type KeyboardEvent } from "react";
import { X } from "lucide-react";
import { MatterManage } from "./MatterManage";

export function ChatSettingsDialog({ matterId, title, agentName, onDeleted, onClose }: {
  matterId: string;
  title: string;
  agentName: string;
  onDeleted: () => void;
  onClose: () => void;
}) {
  const panel = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (typeof document === "undefined") return;
    const opener = document.activeElement as HTMLElement | null;
    panel.current?.querySelector<HTMLElement>(".dialog-close")?.focus();
    return () => opener?.focus?.();
  }, []);

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === "Escape") { e.preventDefault(); onClose(); return; }
    if (e.key !== "Tab" || !panel.current) return;
    const focusable = Array.from(panel.current.querySelectorAll<HTMLElement>(
      "button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary"));
    if (focusable.length === 0) return;
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }

  return <>
    <div className="look-backdrop" aria-hidden="true" onClick={onClose} />
    <div className="look-dialog chat-settings" role="dialog" aria-modal="true" aria-labelledby="chat-settings-title"
      ref={panel} onKeyDown={onKeyDown}>
      <header className="look-head">
        <h2 id="chat-settings-title">Chat settings</h2>
        <button type="button" className="icon-btn dialog-close" aria-label="Close" onClick={onClose}>
          <X size={18} aria-hidden="true" />
        </button>
      </header>
      <p className="look-lede">
        For “{title}”: export a copy, choose whether {agentName} remembers it, or delete it.
      </p>
      <MatterManage key={matterId} matterId={matterId} matterTitle={title} onDeleted={() => { onClose(); onDeleted(); }} />
    </div>
  </>;
}
