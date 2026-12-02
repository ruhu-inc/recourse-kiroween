// Accessible tabs (WAI-ARIA tabs pattern): arrow keys, Home and End move
// between tabs; the selected tab is the only one in the Tab order. Panels are
// mounted on first visit and kept afterwards, so switching back keeps work in
// progress and does not reload data.
import { useRef, useState, type KeyboardEvent, type ReactNode } from "react";

export interface TabSpec {
  id: string;
  label: string;
  icon?: ReactNode;
  count?: number;
  // Accessible description of the count, e.g. "2 awaiting review".
  countLabel?: string;
  panel: ReactNode;
}

export function Tabs({ tabs, selected, onSelect, label, listOnNarrowOnly = false }: {
  tabs: TabSpec[];
  selected: string;
  onSelect: (id: string) => void;
  label: string;
  // The app's sidebar already lists these sections on wider screens, so the
  // row of tabs shows only on phones.
  listOnNarrowOnly?: boolean;
}) {
  const [visited, setVisited] = useState<Set<string>>(() => new Set([selected]));
  if (!visited.has(selected)) setVisited(new Set(visited).add(selected));
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});

  function move(event: KeyboardEvent, index: number) {
    const last = tabs.length - 1;
    const next = event.key === "ArrowRight" ? (index === last ? 0 : index + 1)
      : event.key === "ArrowLeft" ? (index === 0 ? last : index - 1)
      : event.key === "Home" ? 0 : event.key === "End" ? last : null;
    if (next === null) return;
    event.preventDefault();
    onSelect(tabs[next].id);
    refs.current[tabs[next].id]?.focus();
  }

  return (
    <>
      <div className={listOnNarrowOnly ? "tabs tabs-narrow-only" : "tabs"} role="tablist" aria-label={label}>
        {tabs.map((tab, index) => {
          const active = tab.id === selected;
          return (
            <button
              key={tab.id}
              ref={(el) => { refs.current[tab.id] = el; }}
              id={`tab-${tab.id}`}
              className="tab"
              role="tab"
              type="button"
              aria-selected={active}
              aria-controls={`panel-${tab.id}`}
              tabIndex={active ? 0 : -1}
              onClick={() => onSelect(tab.id)}
              onKeyDown={(e) => move(e, index)}
            >
              {tab.icon}
              <span>{tab.label}</span>
              {tab.count ? (
                <span className="tab-count" aria-label={tab.countLabel ?? String(tab.count)}>
                  {tab.count}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>
      {tabs.map((tab) => visited.has(tab.id) && (
        <div
          key={tab.id}
          id={`panel-${tab.id}`}
          className="tab-panel"
          role="tabpanel"
          aria-labelledby={`tab-${tab.id}`}
          hidden={tab.id !== selected}
          tabIndex={0}
        >
          {tab.panel}
        </div>
      ))}
    </>
  );
}
