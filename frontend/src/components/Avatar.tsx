// Identity for everyone in a conversation. Shape says what it is:
//   own-agent — your personal agent: a circle with eyes, in the brand colour
//   agent     — a professional's AI agent: rounded square, initials, eyes badge
//   person    — a human (lawyer, client, firm): circle with initials
// Colour comes from a stable hash of the seed (agent id, else name), so the
// same agent always looks the same. A presence ring shows live state.
import type { Presence } from "./AgentPresence";

export type AvatarKind = "own-agent" | "agent" | "person";
export type AvatarSize = "xs" | "sm" | "md" | "lg";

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
}: {
  name: string;
  kind: AvatarKind;
  seed?: string | null;
  size?: AvatarSize;
  presence?: Presence;
  // When set, the avatar is announced on its own; otherwise it is decorative
  // because the name is already written next to it.
  label?: string;
}) {
  const hue = avatarHue(seed || name);
  const classes = [
    "avatar", `avatar-${kind}`, `avatar-${size}`,
    presence ? `presence-${presence}` : "",
  ].filter(Boolean).join(" ");
  const style = kind === "own-agent" ? undefined : {
    background: `var(--avatar-${hue}-bg)`,
    color: `var(--avatar-${hue}-fg)`,
  };
  return (
    <span
      className={classes}
      style={style}
      data-hue={kind === "own-agent" ? undefined : hue}
      {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}
    >
      {kind === "own-agent"
        ? <span className="avatar-eyes" />
        : <span className="avatar-initials">{initials(name)}</span>}
      {kind === "agent" && <span className="avatar-ai-badge"><span className="avatar-eyes" /></span>}
    </span>
  );
}
