// Identity for everyone in a conversation. What it shows says what it is:
//   own-agent — your personal agent: a little character with a face, in the
//               body shape, face and colour you chose (see AgentFace)
//   agent     — a professional's AI agent: rounded square, initials, eyes badge
//   person    — a human (lawyer, client, firm): circle with initials
// A face means your agent; initials mean someone else. Other colours come from
// a stable hash of the seed (agent id, else name), so the same agent always
// looks the same. There is no ring around an avatar: your agent's face shows
// live state (styles.css) and the status text beside it says it.
import type React from "react";
import type { Presence } from "./AgentPresence";
import { AgentFace } from "./AgentFace";
import { colorHue, useAgentAppearance, type AgentAppearance } from "../lib/agentAppearance";

export type { AvatarKind } from "../lib/timeline";
import type { AvatarKind } from "../lib/timeline";
export type AvatarSize = "xs" | "sm" | "md" | "lg" | "xl";

const HUES = 8;
const STOP_WORDS = new Set(["and", "&", "of", "the", "llp", "ltd", "llc", "inc", "plc", "for"]);

export function avatarHue(seed: string): number {
  // FNV-1a: tiny, stable across sessions and machines.
  let hash = 0x811c9dc5;
  for (let i = 0; i < seed.length; i += 1) {
    hash ^= seed.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0) % HUES;
}

export function initials(name: string): string {
  const words = name.split(/\s+/).map((w) => w.replace(/[^\p{L}\p{N}]/gu, ""))
    .filter((w) => w && !STOP_WORDS.has(w.toLowerCase()));
  if (words.length === 0) return "?";
  // One word gets one letter ("You" is Y, not YO); two or more get two.
  const letters = words.length === 1 ? words[0][0] : words[0][0] + words[1][0];
  return letters.toUpperCase();
}

export function Avatar({
  name,
  kind,
  seed,
  size = "md",
  presence,
  label,
  appearance,
  alive = false,
}: {
  name: string;
  kind: AvatarKind;
  seed?: string | null;
  size?: AvatarSize;
  presence?: Presence;
  // When set, the avatar is announced on its own; otherwise it is decorative
  // because the name is already written next to it.
  label?: string;
  // Your own agent's look; defaults to the one you chose (see agentAppearance).
  appearance?: AgentAppearance;
  // Your agent breathes, blinks and glances while idle. Only for one large
  // avatar on a screen (the presence card, the look preview), so a
  // conversation full of small avatars stays still.
  alive?: boolean;
}) {
  const chosen = useAgentAppearance();
  const look = appearance ?? chosen;
  const hue = avatarHue(seed || name);
  const ownHue = kind === "own-agent" ? colorHue(look.color) : null;
  const classes = [
    "avatar", `avatar-${kind}`, `avatar-${size}`,
    presence ? `presence-${presence}` : "",
    alive && kind === "own-agent" ? "avatar-alive" : "",
  ].filter(Boolean).join(" ");
  // Your agent in Recourse blue keeps the brand style from CSS; any other
  // colour, and every professional or person, uses an identity hue. Your
  // agent's body is drawn in SVG from --av-bg / --av-fg; the others are a
  // plain fill.
  const shownHue = kind === "own-agent" ? ownHue : hue;
  const style = shownHue === null ? undefined : kind === "own-agent" ? {
    "--av-bg": `var(--avatar-${shownHue}-bg)`,
    "--av-fg": `var(--avatar-${shownHue}-fg)`,
  } as React.CSSProperties : {
    background: `var(--avatar-${shownHue}-bg)`,
    color: `var(--avatar-${shownHue}-fg)`,
  };
  return (
    <span
      className={classes}
      style={style}
      data-hue={shownHue ?? undefined}
      data-shape={kind === "own-agent" ? look.shape : undefined}
      {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}
    >
      {kind === "own-agent"
        ? <AgentFace style={look.style} shape={look.shape} />
        : <span className="avatar-initials">{initials(name)}</span>}
      {kind === "agent" && <span className="avatar-ai-badge"><span className="avatar-eyes" /></span>}
    </span>
  );
}
