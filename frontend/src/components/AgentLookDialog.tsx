// Choose how your own agent looks: a body shape, a face and a colour, previewed
// live as a character that breathes and blinks. Only you see it, and it
// changes nothing about what the agent can do. A modal dialog: focus moves in,
// stays inside, and returns on close.
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Shuffle, X } from "lucide-react";
import { Avatar } from "./Avatar";
import {
  AVATAR_COLORS,
  AVATAR_SHAPES,
  AVATAR_STYLES,
  sameAppearance,
  surpriseAppearance,
  type AgentAppearance,
} from "../lib/agentAppearance";

export function AgentLookDialog({ name, inSentence, current, onSave, onClose }: {
  name: string;
  // How to refer to the agent mid-sentence ("your agent" until it is named).
  inSentence?: string;
  current: AgentAppearance;
  onSave: (next: AgentAppearance) => Promise<void>;
  onClose: () => void;
}) {
  const [look, setLook] = useState<AgentAppearance>(current);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const panel = useRef<HTMLDivElement | null>(null);
  const changed = !sameAppearance(look, current);

  useEffect(() => {
    if (typeof document === "undefined") return;
    const opener = document.activeElement as HTMLElement | null;
    panel.current?.querySelector<HTMLElement>("[role=radio][aria-checked=true]")?.focus();
    return () => opener?.focus?.();
  }, []);

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === "Escape") { e.preventDefault(); onClose(); return; }
    if (e.key !== "Tab" || !panel.current) return;
    const focusable = Array.from(panel.current.querySelectorAll<HTMLElement>(
      "button:not([disabled]):not([tabindex='-1'])"));
    if (focusable.length === 0) return;
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }

  async function save() {
    setSaving(true);
    setError(null);
    try {
      await onSave(look);
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Your choice wasn't saved. Try again.");
      setSaving(false);
    }
  }

  return <>
    <div className="look-backdrop" aria-hidden="true" onClick={onClose} />
    <div className="look-dialog" role="dialog" aria-modal="true" aria-labelledby="look-title"
      ref={panel} onKeyDown={onKeyDown}>
      <header className="look-head">
        <h2 id="look-title">Choose how {inSentence ?? name} looks</h2>
        <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}>
          <X size={18} aria-hidden="true" />
        </button>
      </header>
      <p className="look-lede">
        Only you see this. It doesn&apos;t change what {inSentence ?? name} can do or who {inSentence ?? name} talks to.
      </p>

      <div className="look-preview">
        {/* A new key on every change replays the little "pop". */}
        <span className="look-preview-stage" key={`${look.shape}-${look.style}-${look.color}`} aria-hidden="true">
          <Avatar kind="own-agent" name={name} size="xl" appearance={look} alive />
        </span>
        <span className="look-preview-name" aria-hidden="true">{name}</span>
        <button type="button" className="secondary look-surprise" onClick={() => setLook((prev) => surpriseAppearance(prev))}>
          <Shuffle size={15} aria-hidden="true" /> Surprise me
        </button>
      </div>

      <h3 className="look-group-title" id="look-shape">Shape</h3>
      <RadioGrid
        labelledBy="look-shape"
        className="look-shapes"
        options={AVATAR_SHAPES}
        value={look.shape}
        onChange={(shape) => setLook((prev) => ({ ...prev, shape }))}
        render={(option) => <>
          <Avatar kind="own-agent" name={name} size="lg" appearance={{ ...look, shape: option.id }} />
          <span>{option.label}</span>
        </>}
      />

      <h3 className="look-group-title" id="look-face">Face</h3>
      <RadioGrid
        labelledBy="look-face"
        className="look-faces"
        options={AVATAR_STYLES}
        value={look.style}
        onChange={(style) => setLook((prev) => ({ ...prev, style }))}
        render={(option) => <>
          <Avatar kind="own-agent" name={name} size="lg" appearance={{ ...look, style: option.id }} />
          <span>{option.label}</span>
        </>}
      />

      <h3 className="look-group-title" id="look-colour">Colour</h3>
      <RadioGrid
        labelledBy="look-colour"
        className="look-colours"
        options={AVATAR_COLORS}
        value={look.color}
        onChange={(color) => setLook((prev) => ({ ...prev, color }))}
        render={(option) => (
          <Avatar kind="own-agent" name={name} size="md" appearance={{ ...look, color: option.id }} />
        )}
        labelOf={(option) => option.label}
      />

      {error && <p className="error" role="alert">{error}</p>}
      <div className="look-actions">
        <button type="button" className="secondary" onClick={onClose} disabled={saving}>Cancel</button>
        <button type="button" className="primary" onClick={() => void save()} disabled={!changed || saving}>
          {saving ? "Saving…" : "Save look"}
        </button>
      </div>
    </div>
  </>;
}

// A row of radio buttons with arrow-key movement (WAI-ARIA radio group):
// only the selected option is in the Tab order.
function RadioGrid<T extends { id: string; label: string }>({
  labelledBy, className, options, value, onChange, render, labelOf,
}: {
  labelledBy: string;
  className: string;
  options: ReadonlyArray<T>;
  value: T["id"];
  onChange: (id: T["id"]) => void;
  render: (option: T) => React.ReactNode;
  labelOf?: (option: T) => string;
}) {
  const group = useRef<HTMLDivElement | null>(null);
  function move(e: KeyboardEvent, index: number) {
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1
      : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    const to = e.key === "Home" ? 0 : e.key === "End" ? options.length - 1
      : step ? (index + step + options.length) % options.length : null;
    if (to === null) return;
    e.preventDefault();
    onChange(options[to].id);
    group.current?.querySelectorAll<HTMLElement>("[role=radio]")[to]?.focus();
  }
  return (
    <div className={`look-grid ${className}`} role="radiogroup" aria-labelledby={labelledBy} ref={group}>
      {options.map((option, index) => {
        const selected = option.id === value;
        return (
          <button key={option.id} type="button" role="radio" aria-checked={selected}
            aria-label={labelOf ? labelOf(option) : option.label}
            tabIndex={selected ? 0 : -1} className="look-option"
            onClick={() => onChange(option.id)} onKeyDown={(e) => move(e, index)}>
            {render(option)}
          </button>
        );
      })}
    </div>
  );
}
