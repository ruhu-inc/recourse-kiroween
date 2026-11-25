// How your own agent looks to you: a body shape, a face and a colour, chosen
// from short lists. Cosmetic only; it is saved on your agent
// (PUT /v1/my-agent/appearance) and never shown to anyone else. Keep these
// lists in step with the backend's AGENT_AVATAR_STYLES / _COLORS / _SHAPES
// (app/api/schemas.py).
import { useSyncExternalStore } from "react";

export type AgentAvatarStyle =
  "classic" | "smile" | "calm" | "wink" | "owl" | "specs" | "spark" | "sprout";
export type AgentAvatarColor =
  "blue" | "indigo" | "violet" | "plum" | "rose" | "orange" | "gold" | "olive" | "cyan";
export type AgentAvatarShape =
  "pebble" | "blob" | "cloud" | "flower" | "cookie" | "shield" | "arch" | "hex";
export interface AgentAppearance { style: AgentAvatarStyle; color: AgentAvatarColor; shape: AgentAvatarShape }

export const DEFAULT_APPEARANCE: AgentAppearance = { style: "classic", color: "blue", shape: "pebble" };

// Body shapes. Each is a character with a face, never a rounded square (that
// is a professional's agent) and never initials (that is someone else).
export const AVATAR_SHAPES: ReadonlyArray<{ id: AgentAvatarShape; label: string }> = [
  { id: "pebble", label: "Pebble" },
  { id: "blob", label: "Blob" },
  { id: "cloud", label: "Cloud" },
  { id: "flower", label: "Flower" },
  { id: "cookie", label: "Cookie" },
  { id: "shield", label: "Shield" },
  { id: "arch", label: "Arch" },
  { id: "hex", label: "Hex" },
];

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

/** A stored or received appearance, or the default when it is missing or unknown.
 * A look saved before shapes existed has no shape and stays round (Pebble). */
export function normaliseAppearance(value: unknown): AgentAppearance {
  const v = value as Partial<AgentAppearance> | null | undefined;
  const style = AVATAR_STYLES.find((s) => s.id === v?.style)?.id;
  const color = AVATAR_COLORS.find((c) => c.id === v?.color)?.id;
  const shape = v?.shape == null ? "pebble" : AVATAR_SHAPES.find((s) => s.id === v.shape)?.id;
  return style && color && shape ? { style, color, shape } : DEFAULT_APPEARANCE;
}

/** A different look at random, for "Surprise me". `pick` is injectable for tests. */
export function surpriseAppearance(
  from: AgentAppearance, pick: (n: number) => number = (n) => Math.floor(Math.random() * n),
): AgentAppearance {
  for (let tries = 0; tries < 8; tries += 1) {
    const next: AgentAppearance = {
      shape: AVATAR_SHAPES[pick(AVATAR_SHAPES.length)].id,
      style: AVATAR_STYLES[pick(AVATAR_STYLES.length)].id,
      color: AVATAR_COLORS[pick(AVATAR_COLORS.length)].id,
    };
    if (!sameAppearance(next, from)) return next;
  }
  return { ...from, shape: from.shape === "blob" ? "cloud" : "blob" };
}

export function sameAppearance(a: AgentAppearance, b: AgentAppearance): boolean {
  return a.style === b.style && a.color === b.color && a.shape === b.shape;
}

export function colorHue(color: AgentAvatarColor): number | null {
  return AVATAR_COLORS.find((c) => c.id === color)?.hue ?? null;
}

// The current person's chosen look, shared by every avatar of their agent. The
// app sets it when the agent loads and when the person picks a new look.
let current: AgentAppearance = DEFAULT_APPEARANCE;
const listeners = new Set<() => void>();

export function setAgentAppearance(next: AgentAppearance): void {
  if (sameAppearance(next, current)) return;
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
