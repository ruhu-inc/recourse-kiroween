// Notifications. Use a toast for the outcome of an action ("Fact confirmed")
// and for errors that are not tied to one field. Keep errors about a specific
// control inline, next to it.
//
// Success and info toasts dismiss themselves; error toasts stay until closed,
// so nobody loses a message they had no time to read (WCAG 2.2.1). Errors are
// announced assertively, everything else politely.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";

export type ToastTone = "success" | "error" | "info";
export interface ToastInput {
  tone?: ToastTone; title?: string; message: string; durationMs?: number;
  // Toasts about one thing share a group; a later toast in that group replaces
  // the earlier ones, so a file refused before a successful upload is not left
  // on screen as if it were current.
  group?: string;
}
interface ToastItem extends Required<Pick<ToastInput, "tone" | "message">> {
  id: number; title?: string; durationMs: number | null; group?: string;
}

type Notify = (toast: ToastInput) => void;
// Without a provider (unit tests, isolated renders) notifications are a no-op.
const ToastContext = createContext<Notify>(() => undefined);

export function useToast(): Notify {
  return useContext(ToastContext);
}

const ICONS = { success: CheckCircle2, error: AlertCircle, info: Info };
const DEFAULT_DURATION: Record<ToastTone, number | null> = { success: 4000, info: 6000, error: null };

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const nextId = useRef(1);
  const dismiss = useCallback((id: number) => setToasts((all) => all.filter((t) => t.id !== id)), []);
  const notify = useCallback<Notify>(({ tone = "info", title, message, durationMs, group }) => {
    setToasts((all) => {
      // The same message twice in a row is one notification, not a stack.
      if (all.some((t) => t.message === message && t.tone === tone)) return all;
      // A success in a group settles it: earlier toasts in the group go.
      const kept = group && tone === "success" ? all.filter((t) => t.group !== group) : all;
      const item = { id: nextId.current++, tone, title, message, group,
        durationMs: durationMs ?? DEFAULT_DURATION[tone] };
      return [...kept.slice(-3), item];
    });
  }, []);
  return (
    <ToastContext.Provider value={notify}>
      {children}
      <section className="toaster" aria-label="Notifications">
        <div className="toaster-polite" role="status" aria-live="polite">
          {toasts.filter((t) => t.tone !== "error").map((t) => <Toast key={t.id} item={t} onClose={dismiss} />)}
        </div>
        <div className="toaster-assertive" role="alert" aria-live="assertive">
          {toasts.filter((t) => t.tone === "error").map((t) => <Toast key={t.id} item={t} onClose={dismiss} />)}
        </div>
      </section>
    </ToastContext.Provider>
  );
}

function Toast({ item, onClose }: { item: ToastItem; onClose: (id: number) => void }) {
  const [paused, setPaused] = useState(false);
  useEffect(() => {
    if (item.durationMs === null || paused) return;
    const timer = setTimeout(() => onClose(item.id), item.durationMs);
    return () => clearTimeout(timer);
  }, [item, paused, onClose]);
  const Icon = ICONS[item.tone];
  return (
    <div className={`toast toast-${item.tone}`}
      onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)} onBlur={() => setPaused(false)}>
      <Icon className="toast-icon" size={18} aria-hidden="true" />
      <div className="toast-body">
        {item.title && <p className="toast-title">{item.title}</p>}
        <p className="toast-message">{item.message}</p>
      </div>
      <button type="button" className="toast-close" aria-label="Dismiss notification" onClick={() => onClose(item.id)}>
        <X size={16} aria-hidden="true" />
      </button>
    </div>
  );
}
