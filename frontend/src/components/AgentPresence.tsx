import { Palette } from "lucide-react";
import { Avatar } from "./Avatar";

// Presence as interface (Grok Bot pattern): the agent's state is shown through
// its avatar, not a separate indicator. Our durable-task states map onto a small
// set of presence modes. Detail is available on hover rather than always shown.

export type Presence =
  | "idle"
  | "thinking"
  | "working"
  | "waiting"
  | "blocked"
  | "done";

export const PRESENCE_LABEL: Record<Presence, string> = {
  idle: "Ready",
  thinking: "Thinking",
  working: "Working",
  waiting: "Waiting for a reply",
  blocked: "Needs your decision",
  done: "Done",
};

// Presence colors are design tokens (--presence-*), so they follow the theme.
const COLOR: Record<Presence, string> = {
  idle: "var(--presence-idle)",
  thinking: "var(--presence-thinking)",
  working: "var(--presence-working)",
  waiting: "var(--presence-waiting)",
  blocked: "var(--presence-blocked)",
  done: "var(--presence-done)",
};

// Map a durable-task state to a presence mode.
export function presenceForTaskState(state: string): Presence {
  switch (state) {
    case "running":
      return "working";
    case "queued":
    case "scheduled":
      return "thinking";
    case "waiting_for_user":
      return "blocked";
    case "waiting_for_agent":
    case "waiting_for_lawyer":
      return "waiting";
    case "paused":
    case "cancelled":
    case "expired":
    case "failed":
      return "idle";
    case "succeeded":
      return "done";
    default:
      return "idle";
  }
}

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
