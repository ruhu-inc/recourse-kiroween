// Heterogeneous transcript (Grok Bot pattern): conversation, system events and
// (later) interactive widgets share one timeline. Each item is typed so we can
// render agent/user/system/review events distinctly but in one stream.
// Everyone who speaks has an avatar (see Avatar.tsx), messages carry their time
// with a separator when the day changes, and while your agent is working a
// typing indicator sits at the end of the conversation.
import { useEffect, useRef } from "react";
import { Avatar, type AvatarKind } from "./Avatar";
import type { Presence } from "./AgentPresence";
import { MessageContent } from "./MessageContent";

// Who an event is about, so it can show their avatar and state.
export interface TimelineActor {
  name: string;
  seed?: string | null;
  kind: AvatarKind;
  presence?: Presence;
}

export type TimelineItem = (
  | { kind: "user"; text: string }
  | { kind: "agent"; text: string }
  | { kind: "system"; text: string; actor?: TimelineActor }
  | { kind: "review"; text: string; reviewer: string }
  // A sharing decision the person made (a granted mandate). Not a review.
  | { kind: "consent"; text: string }
  | {
    kind: "peer";
    text: string;
    // The responding professional agent's display name and its owner, shown
    // from server data so every professional reply identifies as AI and names
    // who stands behind it (never a hardcoded string).
    sender: string;
    senderId?: string | null;
    senderHandle?: string | null;
    ownerDisplayName: string;
    agentType: string | null;
    provenance: string | null;
    authorDisplayName?: string | null;
    // Non-substantive scope of a professional reply, from server data.
    replyScope?: string | null;
  }
) & { at?: string | null };

function provenanceLabel(provenance: string | null): string | null {
  switch (provenance) {
    case "automated_under_policy":
      return "automated under the firm's policy";
    case "human_reviewed":
      return "reviewed by a lawyer before sending";
    case "human_authored":
      return "written by a lawyer";
    default:
      return null;
  }
}

export const SCOPE_LABELS: Record<string, string> = {
  service_information: "Service information",
  scheduling: "Scheduling",
  intake_question: "Intake question",
  legal_advice: "Legal advice",
  legal_opinion: "Legal opinion",
  document_review: "Document review",
};

export function replyScopeLabel(scope?: string | null): string | null {
  if (!scope) return null;
  return Object.prototype.hasOwnProperty.call(SCOPE_LABELS, scope) ? SCOPE_LABELS[scope] : null;
}

function validDate(iso?: string | null): Date | null {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function messageTime(iso?: string | null): string | null {
  const date = validDate(iso);
  return date ? date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : null;
}

export function dayLabel(iso: string, now = new Date()): string {
  const date = new Date(iso);
  const startOf = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOf(now) - startOf(date)) / 86_400_000);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  return date.toLocaleDateString(undefined, {
    weekday: "short", day: "numeric", month: "short",
    ...(date.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }),
  });
}

function Meta({ name, at }: { name?: string; at?: string | null }) {
  const time = messageTime(at);
  if (!name && !time) return null;
  return (
    <div className="msg-meta">
      {name && <span className="msg-meta-name">{name}</span>}
      {time && <time dateTime={at ?? undefined}>{time}</time>}
    </div>
  );
}

export function MatterTimeline({
  items,
  agentName = "Your agent",
  working = null,
}: {
  items: TimelineItem[];
  // Your personal agent's display name, shown beside its messages.
  agentName?: string;
  // Set while your agent is preparing a response: the label screen readers hear.
  working?: string | null;
}) {
  const scroller = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const el = scroller.current;
    if (el && typeof el.scrollTo === "function") {
      el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
    }
  }, [items.length, working]);

  let lastDay: string | null = null;
  return (
    <div className="timeline" ref={scroller}>
      {items.flatMap((item, i) => {
        const date = validDate(item.at);
        const day = date ? date.toDateString() : null;
        const separator = day && day !== lastDay
          ? <div key={`day-${i}`} className="timeline-day" role="separator">
              <span>{dayLabel(item.at as string)}</span>
            </div>
          : null;
        if (day) lastDay = day;
        return separator ? [separator, renderItem(item, i, agentName)] : [renderItem(item, i, agentName)];
      })}
      {working && (
        <div className="msg-row msg-row-start msg-working">
          <Avatar kind="own-agent" name={agentName} size="md" presence="working" />
          <div className="msg msg-agent typing" role="status" aria-live="polite">
            <span className="typing-dots" aria-hidden="true"><i /><i /><i /></span>
            <span className="sr-only">{working}</span>
          </div>
        </div>
      )}
    </div>
  );
}

function renderItem(item: TimelineItem, i: number, agentName: string) {
  switch (item.kind) {
    case "user":
      return (
        <div key={i} className="msg-row msg-row-end">
          <div className="msg-stack msg-stack-end">
            <div className="msg msg-user">{item.text}</div>
            <Meta name="You" at={item.at} />
          </div>
        </div>
      );
    case "agent":
      return (
        <div key={i} className="msg-row msg-row-start">
          <Avatar kind="own-agent" name={agentName} size="md" />
          <div className="msg-stack">
            <div className="msg msg-agent">
              <MessageContent text={item.text} />
            </div>
            <Meta name={agentName} at={item.at} />
          </div>
        </div>
      );
    case "peer": {
      const label = provenanceLabel(item.provenance);
      const human = item.provenance === "human_authored";
      return (
        <div key={i} className="msg-row msg-row-start">
          {human
            ? <Avatar kind="person" name={item.authorDisplayName ?? item.ownerDisplayName}
                seed={item.authorDisplayName ?? item.ownerDisplayName} size="md" />
            : <Avatar kind="agent" name={item.sender} seed={item.senderId ?? item.sender} size="md" />}
          <div className="msg-stack">
            <div className="msg msg-peer">
              <div className="msg-peer-head">
                <span className="msg-peer-name">{item.sender}</span>
                {item.senderHandle && <span className="agent-handle">@{item.senderHandle}</span>}
                <span className="msg-peer-ai">{human
                  ? `${item.authorDisplayName ?? "Professional"} for ${item.ownerDisplayName}`
                  : `AI agent for ${item.ownerDisplayName}`}</span>
                {label && <span className="provenance-tag">{label}</span>}
                {replyScopeLabel(item.replyScope) && (
                  <span className="provenance-tag">{replyScopeLabel(item.replyScope)}</span>
                )}
              </div>
              {human
                ? <div className="plain-message">{item.text}</div>
                : <MessageContent text={item.text} />}
            </div>
            <Meta at={item.at} />
          </div>
        </div>
      );
    }
    case "review":
      return (
        <div key={i} className="event event-review">
          Lawyer review ({item.reviewer}): {item.text}
        </div>
      );
    case "consent":
      return (
        <div key={i} className="event event-consent" title={messageTime(item.at) ?? undefined}>
          {item.text}
        </div>
      );
    case "system":
    default:
      return (
        <div key={i} className={item.kind === "system" && item.actor ? "event event-system event-actor" : "event event-system"}
          title={messageTime(item.at) ?? undefined}>
          {item.kind === "system" && item.actor && (
            <Avatar kind={item.actor.kind} name={item.actor.name} seed={item.actor.seed}
              size="xs" presence={item.actor.presence} />
          )}
          <span>{item.text}</span>
        </div>
      );
  }
}
