// Heterogeneous transcript: conversation, system events, and inline visual
// trust cards share one timeline. Each item is typed so we can render
// agent/user/system/review/trust-card events distinctly in one stream.
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Check, Copy } from "lucide-react";
import { Avatar } from "./Avatar";
import { answerSources } from "../lib/sources";
import { MessageContent } from "./MessageContent";
import { TranslateMenu } from "./TranslateMenu";
import { getLanguage, useT } from "../i18n/i18n";
import { titleCase } from "../lib/titleCase";
import { guessLanguage, languageName, useMessageTranslation, useTranslationScope } from "../lib/translation";

if (typeof document !== "undefined") {
  void import("../styles/ux-cards.css").catch(() => {});
}

export type { TimelineActor, TimelineItem, TimelineTrustCard } from "../lib/timeline";
import type { TimelineActor, TimelineItem, TimelineTrustCard } from "../lib/timeline";
import { SUBSTANTIVE_SCOPES, dayLabel, humanReplyLabel, messageTime, provenanceLabel, replyScopeLabel, validDate } from "../lib/timeline";
export { SCOPE_LABELS, dayLabel, messageTime, replyScopeLabel } from "../lib/timeline";

function provenanceClass(provenance: string | null): string {
  switch (provenance) {
    case "automated_under_policy":
      return "provenance-tag provenance-automated";
    case "human_reviewed":
      return "provenance-tag provenance-human-reviewed";
    case "human_authored":
      return "provenance-tag provenance-human-authored";
    default:
      return "provenance-tag";
  }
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

function TrustCardView({
  card,
  text,
  actor,
  at,
}: {
  card: TimelineTrustCard;
  text: string;
  actor?: TimelineActor;
  at?: string | null;
}) {
  const [expanded, setExpanded] = useState(false);
  const variantClass =
    card.variant === "firewall"
      ? "timeline-trust-card timeline-trust-card-firewall"
      : "timeline-trust-card timeline-trust-card-lineage";
  const badgeClass =
    card.variant === "firewall" ? "ux-badge ux-badge-firewall" : "ux-badge ux-badge-lineage";

  return (
    <div
      className={variantClass}
      data-trust-card={card.variant}
      role="status"
      title={messageTime(at) ?? undefined}
    >
      <div className="timeline-trust-header">
        <div className="timeline-trust-title-row">
          {actor && (
            <Avatar
              kind={actor.kind}
              name={actor.name}
              seed={actor.seed}
              size="xs"
              presence={actor.presence}
            />
          )}
          <span>{card.title}</span>
        </div>
        <span className={badgeClass}>{card.badge}</span>
      </div>
      <div className="timeline-trust-body">{text}</div>
      {card.details.length > 0 && (
        <>
          <button
            type="button"
            className="timeline-trust-toggle"
            aria-expanded={expanded}
            onClick={() => setExpanded((prev) => !prev)}
          >
            {expanded ? "Hide audit details" : "Show audit details"}
          </button>
          {expanded && (
            <ul className="timeline-trust-details">
              {card.details.map((line, idx) => (
                <li key={idx}>{line}</li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

export function MatterTimeline({
  items,
  agentName = "Your agent",
  working = null,
  onReply,
  onResearch,
  researchBusy = false,
  onRetryReply,
  retryBusy = false,
}: {
  items: TimelineItem[];
  // Runs the failed reply to the message marked `noReply` again (not resent).
  onRetryReply?: () => void;
  retryBusy?: boolean;
  // Starts a research check on the person's latest question; offered under
  // your agent's latest reply.
  onResearch?: (question: string) => void;
  researchBusy?: boolean;
  // Opens a way to write back to the firm whose agent or lawyer sent a message.
  onReply?: (agentId: string, name: string) => void;
  // Your personal agent's display name, shown beside its messages.
  agentName?: string;
  // Set while your agent is preparing a response: the label screen readers hear.
  working?: string | null;
}) {
  const t = useT();
  const scope = useTranslationScope();
  const own = getLanguage();
  // "Show lawyers' messages in {language}" (Requirement 11.4), remembered per
  // chat on this device.
  const peersKey = scope.matterId ? `recourse.translatePeers.${scope.matterId}` : null;
  const [autoPeers, setAutoPeers] = useState(() => {
    try { return Boolean(peersKey && localStorage.getItem(peersKey) === own); } catch { return false; }
  });
  useEffect(() => {
    try { setAutoPeers(Boolean(peersKey && localStorage.getItem(peersKey) === own)); } catch { setAutoPeers(false); }
  }, [peersKey, own]);
  function switchPeers(on: boolean) {
    setAutoPeers(on);
    try {
      if (!peersKey) return;
      if (on) localStorage.setItem(peersKey, own); else localStorage.removeItem(peersKey);
    } catch { /* storage unavailable: the switch still works for this visit */ }
  }
  const canSwitchPeers = scope.enabled && Boolean(scope.matterId) && scope.languages.includes(own)
    && items.some((item) => item.kind === "peer");
  const scroller = useRef<HTMLDivElement | null>(null);
  // Messages already there when a chat opens are history: they appear at once,
  // scrolled to the newest, instead of animating in one by one while the view
  // smooth-scrolls past them (which looked like an empty chat). Only messages
  // that arrive afterwards rise in.
  const historyCount = useRef<number | null>(null);
  if (items.length === 0) historyCount.current = null;
  else if (historyCount.current === null) historyCount.current = items.length;
  const shownBefore = useRef(0);
  useEffect(() => {
    const el = scroller.current;
    const opening = shownBefore.current === 0;
    shownBefore.current = items.length;
    if (el && typeof el.scrollTo === "function") {
      el.scrollTo({ top: el.scrollHeight, behavior: opening ? "auto" : "smooth" });
    }
  }, [items.length, working]);

  // The research button sits under your agent's latest ordinary reply, and
  // asks about the question that reply answered.
  let latestReply = -1;
  items.forEach((item, i) => { if (item.kind === "agent") latestReply = i; });
  const latest = latestReply >= 0 ? items[latestReply] : null;
  const asked = latestReply >= 0
    ? [...items.slice(0, latestReply)].reverse().find((item) => item.kind === "user" && !item.research)
    : undefined;
  const research = onResearch && latest?.kind === "agent" && !latest.research && asked?.kind === "user"
    ? { index: latestReply, start: () => onResearch(asked.text), busy: researchBusy }
    : null;

  let lastDay: string | null = null;
  const history: ReactNode[] = [];
  const fresh: ReactNode[] = [];
  items.forEach((item, i) => {
    const date = validDate(item.at);
    const day = date ? date.toDateString() : null;
    const into = i < (historyCount.current ?? 0) ? history : fresh;
    if (day && day !== lastDay) {
      into.push(
        <div key={`day-${i}`} className="timeline-day" role="separator">
          <span>{dayLabel(item.at as string)}</span>
        </div>,
      );
    }
    if (day) lastDay = day;
    into.push(renderItem(item, i, agentName, {
      agentLanguage: scope.agentLanguage, autoPeers, onReply,
      research: research?.index === i ? research : null,
      retry: onRetryReply ? { start: onRetryReply, busy: retryBusy } : null,
      t,
    }));
  });
  return (
    <div className="timeline" ref={scroller}>
      {canSwitchPeers && <label className="translate-switch">
        <input type="checkbox" role="switch" checked={autoPeers} onChange={(e) => switchPeers(e.target.checked)} />
        <span>{t("translate.peersSwitch", { language: languageName(own) })}</span>
      </label>}
      {history.length > 0 && <div className="timeline-history">{history}</div>}
      {fresh}
      {working && (
        <div className="msg-row msg-row-start msg-working">
          <Avatar kind="own-agent" name={agentName} size="sm" presence="working" />
          <div className="msg msg-agent typing" role="status" aria-live="polite">
            <span className="typing-dots" aria-hidden="true"><i /><i /><i /></span>
            <WorkingStage />
            <span className="sr-only">{working}</span>
          </div>
        </div>
      )}
    </div>
  );
}

// What your agent is doing while you wait, in plain words. Replies take a
// while, so the words move on as time passes instead of three dots alone.
export const WORKING_STAGES = [
  { after: 0, key: "chat.statusReading" },
  { after: 4000, key: "chat.statusChecking" },
  { after: 12000, key: "chat.statusWriting" },
] as const;

function WorkingStage() {
  const t = useT();
  const [stage, setStage] = useState(0);
  useEffect(() => {
    const timers = WORKING_STAGES.slice(1).map((s, i) => setTimeout(() => setStage(i + 1), s.after));
    return () => timers.forEach(clearTimeout);
  }, []);
  return <span className="typing-stage" aria-hidden="true">{t(WORKING_STAGES[stage].key)}</span>;
}

function AnswerTime({ at }: { at?: string | null }) {
  const time = messageTime(at);
  return time ? <time className="answer-time" dateTime={at ?? undefined}>{time}</time> : null;
}

// An answer's text and, under it, the pages it cites and a copy button. Each
// cited link carries a numbered marker; pressing it opens the numbered list
// at that source. Sources come only from links in the answer itself.
function CitedAnswer({ text, bodyClass, tags, plain = false, shownIn = null, auto = false }: {
  text: string;
  bodyClass: string;
  tags?: ReactNode;
  plain?: boolean;
  // The language the text is in, when known (your agent's replies).
  shownIn?: string | null;
  // Translate into the person's language as it shows (lawyers' messages, when switched on).
  auto?: boolean;
}) {
  const t = useT();
  const scope = useTranslationScope();
  const translation = useMessageTranslation(text, auto);
  const tr = translation.state;
  const shownText = tr.state === "translated" && !tr.same ? tr.text : text;
  const sources = answerSources(shownText);
  const [open, setOpen] = useState(false);
  const [cited, setCited] = useState<number | null>(null);
  const cite = (index: number) => {
    setOpen(true);
    setCited(index);
  };
  const translateMenu = scope.enabled && scope.matterId && scope.languages.length > 0 ? (
    <TranslateMenu languages={scope.languages}
      shownIn={tr.state === "translated" ? tr.target : shownIn ?? guessLanguage(text)}
      active={tr.state === "translated" && !tr.same}
      from={tr.state === "translated" ? tr.from : shownIn}
      onPick={translation.translate} onOriginal={translation.showOriginal} />
  ) : null;
  return <>
    <div className={bodyClass} lang={tr.state === "translated" && !tr.same ? tr.target : undefined}>
      {tags}
      {tr.state === "translating" ? (
        <div className="translating" role="status">
          <p className="translate-note">{t("translate.translating", { language: languageName(tr.target) })}</p>
          <span className="skeleton-line" /><span className="skeleton-line" /><span className="skeleton-line short" />
        </div>
      ) : plain
        ? <div className="plain-message" dir="auto">{shownText}</div>
        : <MessageContent text={shownText} citations={sources.map((s) => s.url)} onCite={cite} />}
      {tr.state === "translated" && (
        <p className="translate-note">
          {tr.same
            ? t("translate.sameLanguage", { language: languageName(tr.target) })
            : tr.from ? t("translate.translatedFrom", { language: languageName(tr.from) }) : t("translate.translatedBy")}
          {!tr.same && <>{" · "}<button type="button" className="link-btn" onClick={translation.showOriginal}>
            {t("translate.showOriginal")}</button></>}
        </p>
      )}
      {tr.state === "failed" && <p className="translate-note" role="status">{t("translate.failed")}</p>}
    </div>
    <AnswerActions text={shownText} sources={sources} open={open}
      onToggle={() => { setOpen((v) => !v); setCited(null); }} cited={cited} translate={translateMenu} />
  </>;
}

function AnswerActions({ text, sources, open, onToggle, cited, translate }: {
  text: string;
  sources: ReturnType<typeof answerSources>;
  open: boolean;
  onToggle: () => void;
  cited: number | null;
  // The Translate icon and its menu, beside Copy (Requirement 11.1).
  translate?: ReactNode;
}) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  const listId = useId();
  const canCopy = typeof navigator !== "undefined" && Boolean(navigator.clipboard?.writeText);
  const links = useRef<(HTMLAnchorElement | null)[]>([]);

  // A marker was pressed: bring its source into view and move focus to it, so
  // keyboard and screen reader users land on the source they asked for.
  useEffect(() => {
    if (!open || cited === null) return;
    const link = links.current[cited];
    if (!link) return;
    link.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
    link.focus({ preventScroll: true });
  }, [open, cited]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard access refused: nothing to undo; the text stays selectable.
    }
  }

  if (sources.length === 0 && !canCopy && !translate) return null;
  return (
    <div className="answer-actions">
      {sources.length > 0 && (
        <button type="button" className="source-toggle" aria-expanded={open} aria-controls={listId}
          onClick={onToggle}>
          <span className="source-stack" aria-hidden="true">
            {sources.slice(0, 3).map((source) => (
              <span key={source.url} className="source-dot">{source.site.charAt(0).toUpperCase()}</span>
            ))}
          </span>
          {t("answer.sources", { count: sources.length })}
        </button>
      )}
      {canCopy && (
        <button type="button" className="answer-icon-btn" onClick={() => void copy()}
          aria-label={copied ? t("answer.copied") : t("answer.copyReply")} title={copied ? t("answer.copied") : t("answer.copy")}>
          {copied ? <Check size={15} aria-hidden="true" /> : <Copy size={15} aria-hidden="true" />}
        </button>
      )}
      {translate}
      {sources.length > 0 && open && (
        <ol id={listId} className="answer-sources">
          {sources.map((source, index) => (
            <li key={source.url} className={cited === index ? "is-cited" : undefined}>
              <a href={source.url} target="_blank" rel="noopener noreferrer"
                ref={(el) => { links.current[index] = el; }}>
                <span className="source-site">
                  <span className="source-num" aria-label={`Source ${index + 1}:`}>{index + 1}</span>
                  {source.site}
                </span>
                <span className="source-title">{source.title}</span>
              </a>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

function renderItem(item: TimelineItem, i: number, agentName: string,
  { agentLanguage, autoPeers, onReply, research, retry, t }: {
    agentLanguage: string | null; autoPeers: boolean;
    onReply?: (agentId: string, name: string) => void;
    research: { start: () => void; busy: boolean } | null;
    retry: { start: () => void; busy: boolean } | null;
    t: ReturnType<typeof useT>;
  }) {
  switch (item.kind) {
    case "user":
      // A research check asked for from the Inspector or the chat's button is
      // marked as such: the person didn't type it as a message.
      return (
        <div key={i} className={item.sending ? "msg-row msg-row-end is-sending" : "msg-row msg-row-end"}>
          <div className="msg-stack msg-stack-end">
            {item.research && <span className="msg-label">{t("chat.researchRequest")}</span>}
            <div className={item.research ? "msg msg-user msg-research" : "msg msg-user"}>{item.text}</div>
            {item.sending
              ? <div className="msg-meta" role="status"><span>{t("chat.sending")}</span></div>
              : <Meta name="You" at={item.at} />}
            {item.noReply && !item.sending && (
              // Its reply failed (also after a reload): say so, with a way to run it again.
              <div className="msg-meta msg-no-reply" role="status">
                <span>{t("chat.noReply")}</span>
                {retry && <>
                  <span aria-hidden="true">·</span>
                  <button type="button" className="link-btn" disabled={retry.busy} onClick={retry.start}>
                    {titleCase(t("chat.tryAgain"))}
                  </button>
                </>}
              </div>
            )}
          </div>
        </div>
      );
    case "agent":
      // An answer reads like a page, not a chat bubble: a one-line header,
      // the text, then its sources and a copy button.
      return (
        <div key={i} className="msg-row answer-row">
          <div className="answer-head">
            <Avatar kind="own-agent" name={agentName} size="sm" />
            <span className="answer-name">{agentName}</span>
            <AnswerTime at={item.at} />
          </div>
          <CitedAnswer text={item.text} bodyClass="msg msg-agent answer-body" shownIn={agentLanguage} />
          {item.cutShort && <p className="translate-note answer-cut-short" role="note">{t("chat.cutShort")}</p>}
          {research && (
            <div className="answer-actions answer-research">
              <button type="button" className="secondary small" disabled={research.busy}
                title={t("chat.researchHint")} onClick={research.start}>
                {research.busy ? t("chat.startingResearch") : titleCase(t("chat.startResearch"))}
              </button>
            </div>
          )}
        </div>
      );
    case "peer": {
      const human = item.provenance === "human_authored";
      // A firm member's own reply carries one plain label in its header; the
      // firm's internal reply type is not shown unless it is substantive.
      const label = human ? null : provenanceLabel(item.provenance);
      const scopeText = human && !(item.replyScope && SUBSTANTIVE_SCOPES.has(item.replyScope))
        ? null
        : replyScopeLabel(item.replyScope);
      const scopeClass =
        item.replyScope && SUBSTANTIVE_SCOPES.has(item.replyScope)
          ? "provenance-tag provenance-scope provenance-scope-substantive"
          : "provenance-tag provenance-scope";
      // A firm's reply keeps a teal rule down its side and always says it is
      // an AI agent (or a named lawyer) and whose, so it is never mistaken for
      // your own agent.
      return (
        <div key={i} className="msg-row answer-row answer-peer">
          <div className="answer-head msg-peer-head">
            {human
              ? <Avatar kind="person" name={item.authorDisplayName ?? item.ownerDisplayName}
                  seed={item.authorDisplayName ?? item.ownerDisplayName} size="sm" />
              : <Avatar kind="agent" name={item.sender} seed={item.senderId ?? item.sender} size="sm" />}
            {human
              ? <span className="msg-peer-name">{humanReplyLabel(item.ownerDisplayName || item.sender)}</span>
              : <>
                <span className="msg-peer-name">{item.sender}</span>
                {item.senderHandle && <span className="agent-handle">@{item.senderHandle}</span>}
                <span className="msg-peer-ai">{`AI agent for ${item.ownerDisplayName}`}</span>
              </>}
            <AnswerTime at={item.at} />
          </div>
          <CitedAnswer text={item.text} bodyClass="msg msg-peer answer-body" plain={human} auto={autoPeers}
            tags={(label || scopeText) && <div className="answer-tags">
              {label && <span className={provenanceClass(item.provenance)}>{label}</span>}
              {scopeText && (
                <span className={scopeClass} data-reply-scope={item.replyScope ?? undefined}>
                  {scopeText}
                </span>
              )}
            </div>} />
          {onReply && item.senderId && (
            <div className="answer-actions">
              <button type="button" className="secondary small"
                onClick={() => onReply(item.senderId!, item.ownerDisplayName || item.sender)}>
                Reply to {item.ownerDisplayName || item.sender}
              </button>
            </div>
          )}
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
      if (item.kind === "system" && item.trustCard) {
        return (
          <TrustCardView
            key={i}
            card={item.trustCard}
            text={item.text}
            actor={item.actor}
            at={item.at}
          />
        );
      }
      return (
        <div
          key={i}
          className={
            item.kind === "system" && item.actor
              ? "event event-system event-actor"
              : "event event-system"
          }
          title={messageTime(item.at) ?? undefined}
        >
          {item.kind === "system" && item.actor && (
            <Avatar
              kind={item.actor.kind}
              name={item.actor.name}
              seed={item.actor.seed}
              size="xs"
              presence={item.actor.presence}
            />
          )}
          <span>{item.text}</span>
        </div>
      );
  }
}
