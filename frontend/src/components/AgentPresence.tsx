import { Palette } from "lucide-react";
import { Avatar } from "./Avatar";

// Presence as interface (Grok Bot pattern): the agent's state is shown through
// its avatar, not a separate indicator. Our durable-task states map onto a small
// set of presence modes. Detail is available on hover rather than always shown.

import { PRESENCE_LABEL, type Presence } from "../lib/timeline";

export { PRESENCE_LABEL, presenceForTaskState, type Presence } from "../lib/timeline";

// Presence colors are design tokens (--presence-*), so they follow the theme.
const COLOR: Record<Presence, string> = {
  idle: "var(--presence-idle)",
  thinking: "var(--presence-thinking)",
  working: "var(--presence-working)",
  waiting: "var(--presence-waiting)",
  blocked: "var(--presence-blocked)",
  done: "var(--presence-done)",
};

export function AgentPresence({
  name,
  presence,
  detail,
  onChangeLook,
}: {
  name: string;
  presence: Presence;
  detail?: string;
  /** Opens the picker for how your agent looks (only shown for your own agent). */
  onChangeLook?: () => void;
}) {
  return (
    <div className="agent-presence" title={detail ?? PRESENCE_LABEL[presence]}>
      <Avatar kind="own-agent" name={name} size="lg" presence={presence} alive />
      <div className="agent-presence-text">
        <div className="agent-name">{name}</div>
        <div className="agent-state" style={{ color: COLOR[presence] }}>
          {PRESENCE_LABEL[presence]}
        </div>
      </div>
      {onChangeLook && (
        <button type="button" className="icon-btn agent-look-btn" onClick={onChangeLook}
          aria-label={`Change how ${name} looks`} title={`Change how ${name} looks`}>
          <Palette size={16} aria-hidden="true" />
        </button>
      )}
    </div>
  );
}
