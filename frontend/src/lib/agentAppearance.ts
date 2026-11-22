// How your own agent looks to you: a face and a colour, chosen from a short
// list. Cosmetic only; it is saved on your agent (PUT /v1/my-agent/appearance)
// and never shown to anyone else. Keep these lists in step with the backend's
// AGENT_AVATAR_STYLES / AGENT_AVATAR_COLORS (app/api/schemas.py).
import { useSyncExternalStore } from "react";

export type AgentAvatarStyle =
  "classic" | "smile" | "calm" | "wink" | "owl" | "specs" | "spark" | "sprout";
export type AgentAvatarColor =
  "blue" | "indigo" | "violet" | "plum" | "rose" | "orange" | "gold" | "olive" | "cyan";
export interface AgentAppearance { style: AgentAvatarStyle; color: AgentAvatarColor }

export const DEFAULT_APPEARANCE: AgentAppearance = { style: "classic", color: "blue" };

export const AVATAR_STYLES: ReadonlyArray<{ id: AgentAvatarStyle; label: string }> = [
  { id: "classic", label: "Classic" },
  { id: "smile", label: "Smile" },
  { id: "calm", label: "Calm" },
  { id: "wink", label: "Wink" },
  { id: "owl", label: "Owl" },
  { id: "specs", label: "Specs" },
  { id: "spark", label: "Spark" },
  { id: "sprout", label: "Sprout" },
];

// "blue" is the brand look; the rest are the design system's eight identity
// hues (--avatar-0…7-*), whose text/background pairs are AA in both themes.
export const AVATAR_COLORS: ReadonlyArray<{ id: AgentAvatarColor; label: string; hue: number | null }> = [
  { id: "blue", label: "Recourse blue", hue: null },
  { id: "indigo", label: "Indigo", hue: 0 },
  { id: "violet", label: "Violet", hue: 1 },
  { id: "plum", label: "Plum", hue: 2 },
  { id: "rose", label: "Rose", hue: 3 },
  { id: "orange", label: "Orange", hue: 4 },
  { id: "gold", label: "Gold", hue: 5 },
  { id: "olive", label: "Olive", hue: 6 },
  { id: "cyan", label: "Cyan", hue: 7 },
];

/** A stored or received appearance, or the default when it is missing or unknown. */
export function normaliseAppearance(value: unknown): AgentAppearance {
  const v = value as Partial<AgentAppearance> | null | undefined;
  const style = AVATAR_STYLES.find((s) => s.id === v?.style)?.id;
  const color = AVATAR_COLORS.find((c) => c.id === v?.color)?.id;
  return style && color ? { style, color } : DEFAULT_APPEARANCE;
}

export function colorHue(color: AgentAvatarColor): number | null {
  return AVATAR_COLORS.find((c) => c.id === color)?.hue ?? null;
}

// The current person's chosen look, shared by every avatar of their agent. The
// app sets it when the agent loads and when the person picks a new look.
let current: AgentAppearance = DEFAULT_APPEARANCE;
const listeners = new Set<() => void>();

export function setAgentAppearance(next: AgentAppearance): void {
  if (next.style === current.style && next.color === current.color) return;
  current = next;
  listeners.forEach((notify) => notify());
}

export function getAgentAppearance(): AgentAppearance {
  return current;
}

function subscribe(notify: () => void): () => void {
  listeners.add(notify);
  return () => listeners.delete(notify);
}

export function useAgentAppearance(): AgentAppearance {
  return useSyncExternalStore(subscribe, getAgentAppearance, getAgentAppearance);
}
