// The faces a person can choose for their own agent. All share the brand's
// "eyes" motif and sit in a circle, so your agent never looks like a
// professional's agent (a rounded square with initials). Elements with the
// "eye" class blink while the agent works. Drawn on a 24-unit grid in
// currentColor, so any avatar colour applies.
import type { AgentAvatarStyle } from "../lib/agentAppearance";

export function AgentFace({ style }: { style: AgentAvatarStyle }) {
  return (
    <svg className="avatar-face" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" focusable="false">
      <FaceParts style={style} />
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
