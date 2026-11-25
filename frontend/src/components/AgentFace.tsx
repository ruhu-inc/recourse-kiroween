// Your own agent as a small character: a body shape, a face and a colour,
// chosen by you (see agentAppearance). Every look has eyes and is never a
// rounded square with initials, so your agent never looks like a
// professional's agent or a person. Drawn on a 24-unit grid; the body takes
// its colours from --av-bg and --av-fg (set on the avatar), the face is drawn
// in currentColor. Classes drive the motion in styles.css: .avatar-body
// (turns, for round-symmetric shapes), .avatar-features (glances), .eye
// (blinks).
import { useId } from "react";
import type { AgentAvatarShape, AgentAvatarStyle } from "../lib/agentAppearance";

export const SHAPE_PATHS: Record<AgentAvatarShape, string> = {
  pebble: "M12 1a11 11 0 1 1 0 22a11 11 0 1 1 0-22z",
  blob: "M12 2.4C12.8 2.6 13.6 2.9 14.4 3.2C15.1 3.4 15.8 3.7 16.6 4.1C17.3 4.4 18.1 4.7 18.8 5.2C19.5 5.7 20.3 6.2 20.9 6.8C21.6 7.5 22.2 8.3 22.6 9.2C23 10 23.3 11 23.3 12C23.4 13 23.2 14 22.9 14.9C22.6 15.8 22 16.7 21.4 17.4C20.8 18.2 20.1 18.8 19.3 19.3C18.6 19.9 17.8 20.3 17 20.6C16.2 21 15.4 21.3 14.5 21.5C13.7 21.7 12.9 21.8 12 21.8C11.1 21.9 10.3 21.8 9.4 21.6C8.6 21.4 7.7 21.1 7 20.7C6.2 20.3 5.5 19.7 4.9 19.1C4.3 18.5 3.7 17.8 3.3 17C2.8 16.3 2.5 15.5 2.2 14.6C1.9 13.8 1.6 12.9 1.5 12C1.4 11.1 1.4 10.1 1.5 9.2C1.7 8.3 1.9 7.3 2.4 6.4C2.8 5.6 3.4 4.7 4.1 4.1C4.8 3.5 5.7 2.9 6.6 2.6C7.5 2.3 8.4 2.1 9.4 2.1C10.3 2.1 11.2 2.2 12 2.4Z",
  cloud: "M6.2 20.6C3.3 20.6 1.2 18.4 1.2 15.7c0-2.4 1.7-4.4 4-4.8C5.5 6.6 8.6 3.3 12.5 3.3c3.3 0 6 2.2 6.9 5.3 2.5.5 4.4 2.8 4.4 5.5 0 3.5-2.6 6.5-6 6.5z",
  flower: "M12 0.8C12.8 0.8 13.8 1.9 14.5 2.6C15.2 3.3 15.4 4.5 16.1 4.9C16.8 5.4 17.9 4.9 18.9 5.1C19.8 5.4 21.3 5.7 21.7 6.4C22.2 7.1 21.6 8.6 21.4 9.5C21.1 10.4 20.1 11.2 20.1 12C20.1 12.8 21.1 13.6 21.4 14.5C21.6 15.4 22.2 16.9 21.7 17.6C21.3 18.3 19.8 18.6 18.9 18.9C17.9 19.1 16.8 18.6 16.1 19.1C15.4 19.5 15.2 20.7 14.5 21.4C13.8 22.1 12.8 23.3 12 23.3C11.2 23.3 10.2 22.1 9.5 21.4C8.8 20.7 8.6 19.5 7.9 19.1C7.2 18.6 6.1 19.1 5.1 18.9C4.2 18.6 2.7 18.3 2.3 17.6C1.8 16.9 2.4 15.4 2.6 14.5C2.9 13.6 3.9 12.8 3.9 12C3.9 11.2 2.9 10.4 2.6 9.5C2.4 8.6 1.8 7.1 2.3 6.4C2.7 5.7 4.2 5.4 5.1 5.1C6.1 4.9 7.2 5.4 7.9 4.9C8.6 4.5 8.8 3.3 9.5 2.6C10.2 1.9 11.2 0.7 12 0.8Z",
  cookie: "M12 0.8C12.4 0.7 12.9 1.1 13.3 1.4C13.8 1.6 14.1 2.2 14.5 2.4C14.8 2.7 15.2 2.8 15.6 2.8C16.1 2.8 16.7 2.6 17.2 2.6C17.7 2.6 18.2 2.6 18.6 2.9C19 3.2 19.2 3.7 19.3 4.2C19.5 4.6 19.5 5.3 19.6 5.7C19.8 6.1 20 6.4 20.4 6.7C20.7 7 21.3 7.1 21.7 7.4C22.1 7.7 22.6 8.1 22.7 8.5C22.8 8.9 22.7 9.5 22.5 10C22.4 10.5 22 10.9 21.9 11.4C21.8 11.8 21.8 12.2 21.9 12.6C22 13.1 22.4 13.5 22.5 14C22.7 14.5 22.8 15.1 22.7 15.5C22.6 15.9 22.1 16.3 21.7 16.6C21.3 16.9 20.7 17 20.4 17.3C20 17.6 19.8 17.9 19.6 18.3C19.5 18.7 19.5 19.4 19.3 19.8C19.2 20.3 19 20.8 18.6 21.1C18.2 21.4 17.7 21.4 17.2 21.4C16.7 21.4 16.1 21.2 15.6 21.2C15.2 21.2 14.8 21.3 14.5 21.6C14.1 21.8 13.8 22.4 13.3 22.6C12.9 22.9 12.4 23.3 12 23.3C11.6 23.3 11.1 22.9 10.7 22.6C10.2 22.4 9.9 21.8 9.5 21.6C9.2 21.3 8.8 21.2 8.4 21.2C7.9 21.2 7.3 21.4 6.8 21.4C6.3 21.4 5.8 21.4 5.4 21.1C5 20.8 4.8 20.3 4.7 19.8C4.5 19.4 4.5 18.7 4.4 18.3C4.2 17.9 4 17.6 3.6 17.3C3.3 17 2.7 16.9 2.3 16.6C1.9 16.3 1.4 15.9 1.3 15.5C1.2 15.1 1.3 14.5 1.5 14C1.6 13.5 2 13.1 2.1 12.6C2.2 12.2 2.2 11.8 2.1 11.4C2 10.9 1.6 10.5 1.5 10C1.3 9.5 1.2 8.9 1.3 8.5C1.4 8.1 1.9 7.7 2.3 7.4C2.7 7.1 3.3 7 3.6 6.7C4 6.4 4.2 6.1 4.4 5.7C4.5 5.3 4.5 4.6 4.7 4.2C4.8 3.7 5 3.2 5.4 2.9C5.8 2.6 6.3 2.6 6.8 2.6C7.3 2.6 7.9 2.8 8.4 2.8C8.8 2.8 9.2 2.7 9.5 2.4C9.9 2.2 10.2 1.6 10.7 1.4C11.1 1.1 11.6 0.8 12 0.8Z",
  shield: "M12 1.6c3 0 6 1 8.2 2.3.5.3.8.8.8 1.4v6c0 5.4-3.6 9.6-9 11.3-5.4-1.7-9-5.9-9-11.3v-6c0-.6.3-1.1.8-1.4C6 2.6 9 1.6 12 1.6z",
  arch: "M2.8 21.2V11.2a9.2 9.2 0 0 1 18.4 0v10a1.6 1.6 0 0 1-1.6 1.6H4.4a1.6 1.6 0 0 1-1.6-1.6z",
  hex: "M12 1.3c.6 0 1.1.1 1.6.4l7.1 4.1c1 .6 1.6 1.6 1.6 2.8v6.8c0 1.2-.6 2.2-1.6 2.8l-7.1 4.1c-1 .6-2.2.6-3.2 0L3.3 18.2c-1-.6-1.6-1.6-1.6-2.8V8.6c0-1.2.6-2.2 1.6-2.8l7.1-4.1c.5-.3 1-.4 1.6-.4z",
};

export function AgentFace({ style, shape = "pebble" }: { style: AgentAvatarStyle; shape?: AgentAvatarShape }) {
  // useId gives ":r1:"; colons are awkward inside url(#…), so drop them.
  const fill = `av-fill-${useId().replace(/:/g, "")}`;
  return (
    <svg className="avatar-face" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" focusable="false">
      <defs>
        <radialGradient id={fill} cx="34%" cy="26%" r="82%">
          <stop offset="0" className="avatar-fill-light" />
          <stop offset="0.55" className="avatar-fill-mid" />
          <stop offset="1" className="avatar-fill-deep" />
        </radialGradient>
      </defs>
      <path className="avatar-body" d={SHAPE_PATHS[shape]} fill={`url(#${fill})`} />
      <ellipse className="avatar-shine" cx="8.4" cy="6.9" rx="2.6" ry="1.4" transform="rotate(-32 8.4 6.9)" />
      <g className="avatar-features"><FaceParts style={style} /></g>
    </svg>
  );
}

function FaceParts({ style }: { style: AgentAvatarStyle }) {
  switch (style) {
    case "smile":
      return <><circle className="eye" cx="9" cy="10.6" r="1.45"/><circle className="eye" cx="15" cy="10.6" r="1.45"/><path d="M8.9 14.4q3.1 2.6 6.2 0" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/></>;
    case "calm":
      return <><path className="eye" d="M7.4 12.2q1.6-2.2 3.2 0M13.4 12.2q1.6-2.2 3.2 0" fill="none" stroke="currentColor" strokeWidth="1.55" strokeLinecap="round"/><path d="M10.6 15.2q1.4 1 2.8 0" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round"/></>;
    case "wink":
      return <><circle className="eye" cx="9" cy="11" r="1.5"/><path className="eye" d="M13.4 11.4q1.6-1.6 3.2 0" fill="none" stroke="currentColor" strokeWidth="1.55" strokeLinecap="round"/><path d="M9.4 14.8q2.6 1.8 5.2 0" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round"/></>;
    case "owl":
      return <><path d="M6.4 7.6l1.2-2.6 1.9 2.1zM17.6 7.6l-1.2-2.6-1.9 2.1z"/><circle cx="9" cy="11.6" r="2.9" fill="none" stroke="currentColor" strokeWidth="1.35"/><circle cx="15" cy="11.6" r="2.9" fill="none" stroke="currentColor" strokeWidth="1.35"/><circle className="eye" cx="9" cy="11.6" r="1.2"/><circle className="eye" cx="15" cy="11.6" r="1.2"/><path d="M11 15.1h2l-1 1.6z"/></>;
    case "specs":
      return <><rect x="6.1" y="9.3" width="5.1" height="4.2" rx="1.3" fill="none" stroke="currentColor" strokeWidth="1.2"/><rect x="12.8" y="9.3" width="5.1" height="4.2" rx="1.3" fill="none" stroke="currentColor" strokeWidth="1.2"/><path d="M11.2 10.6h1.6" stroke="currentColor" strokeWidth="1.1"/><circle className="eye" cx="8.65" cy="11.4" r="0.95"/><circle className="eye" cx="15.35" cy="11.4" r="0.95"/><path d="M10.7 16q1.3.8 2.6 0" fill="none" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round"/></>;
    case "spark":
      return <><rect className="eye" x="7.8" y="10.6" width="2.4" height="3.4" rx="1.1"/><rect className="eye" x="13.6" y="10.6" width="2.4" height="3.4" rx="1.1"/><path d="M17.2 5.2l.55 1.35 1.35.55-1.35.55-.55 1.35-.55-1.35-1.35-.55 1.35-.55z"/></>;
    case "sprout":
      return <><path d="M12 8.6V6.4" fill="none" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round"/><path d="M12 6.6c-.4-1.5-1.8-2.2-3.1-1.9.2 1.4 1.5 2.2 3.1 1.9zM12 6.4c.4-1.5 1.8-2.2 3.1-1.9-.2 1.4-1.5 2.2-3.1 1.9z"/><circle className="eye" cx="9" cy="12.6" r="1.45"/><circle className="eye" cx="15" cy="12.6" r="1.45"/><path d="M10.6 15.6q1.4.9 2.8 0" fill="none" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round"/></>;
    default:
      return <><rect className="eye" x="7.6" y="10.2" width="2.6" height="3.8" rx="1.1"/><rect className="eye" x="13.8" y="10.2" width="2.6" height="3.8" rx="1.1"/></>;
  }
}
