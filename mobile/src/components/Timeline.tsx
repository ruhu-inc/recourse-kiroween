// A matter's conversation, as the web app's MatterTimeline shows it: your
// messages in a quiet pill, answers like a page (name, text, sources), a
// firm's reply always labelled as an AI agent (or a named lawyer) and whose,
// and system events in plain words. Items come from the shared turnContent.
import { useState, type ReactNode } from "react";
import { Linking, Pressable, View } from "react-native";
import { answerSources } from "@recourse/core/sources";
import {
  dayLabel, humanReplyLabel, messageTime, provenanceLabel, replyScopeLabel, SUBSTANTIVE_SCOPES, validDate,
  type TimelineItem, type TimelineTrustCard,
} from "@recourse/core/timeline";
import { Markdown } from "./Markdown";
import { Txt } from "./ui";
import { radius, space, usePalette } from "@/theme";

export function Timeline({ items, agentName }: { items: TimelineItem[]; agentName: string }) {
  let lastDay = "";
  return (
    <View style={{ gap: space[5] }}>
      {items.map((item, i) => {
        const date = validDate(item.at);
        const day = date ? dayLabel(item.at as string) : "";
        const separator = day && day !== lastDay;
        if (day) lastDay = day;
        return (
          <View key={i} style={{ gap: space[5] }}>
            {separator ? <Txt tone="subtle" size="xs" style={{ textAlign: "center" }}>{day}</Txt> : null}
            <Item item={item} agentName={agentName} />
          </View>
        );
      })}
    </View>
  );
}

function Item({ item, agentName }: { item: TimelineItem; agentName: string }) {
  const c = usePalette();
  switch (item.kind) {
    case "user":
      return (
        <View style={{ alignItems: "flex-end", gap: space[1] }}>
          <View style={{
            backgroundColor: c.bubbleUserBg, borderRadius: radius.bubble, paddingHorizontal: space[4],
            paddingVertical: space[2], maxWidth: "88%",
          }}>
            <Txt selectable size="lg" style={{ color: c.bubbleUserText }}>{item.text}</Txt>
          </View>
          <Meta at={item.at} name="You" />
        </View>
      );
    case "agent":
      return (
        <View style={{ gap: space[2] }}>
          <AnswerHead name={agentName} at={item.at} />
          <CitedAnswer text={item.text} />
        </View>
      );
    case "peer": {
      const human = item.provenance === "human_authored";
      const substantive = !!item.replyScope && SUBSTANTIVE_SCOPES.has(item.replyScope);
      // A firm member's own reply carries one plain label; its internal reply
      // type is shown only when substantive.
      const label = human ? null : provenanceLabel(item.provenance);
      const scope = human && !substantive ? null : replyScopeLabel(item.replyScope);
      return (
        <View style={{ gap: space[2], borderLeftWidth: 2, borderLeftColor: c.peerBorder, paddingLeft: space[3] }}>
          <View style={{ gap: 2 }}>
            <Txt weight="semibold">
              {human ? humanReplyLabel(item.ownerDisplayName || item.sender) : item.sender}
              {!human && item.senderHandle ? <Txt tone="subtle"> @{item.senderHandle}</Txt> : null}
            </Txt>
            <Txt size="sm" style={{ color: c.peerText }}>
              {human ? "" : `AI agent for ${item.ownerDisplayName}`}
              {messageTime(item.at) ? <Txt tone="subtle" size="sm">{`  ${messageTime(item.at)}`}</Txt> : null}
            </Txt>
          </View>
          <CitedAnswer text={item.text} reading={!human} />
          {(label || scope) ? (
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>
              {label ? <Tag>{label}</Tag> : null}
              {scope ? <Tag strong={substantive}>{scope}</Tag> : null}
            </View>
          ) : null}
        </View>
      );
    }
    case "review":
      return <Event>{`Lawyer review (${item.reviewer}): ${item.text}`}</Event>;
    case "consent":
      return <Event>{item.text}</Event>;
    case "system":
    default:
      if (item.kind === "system" && item.trustCard) return <TrustCard card={item.trustCard} text={item.text} />;
      return <Event>{item.text}</Event>;
  }
}

function AnswerHead({ name, at }: { name: string; at?: string | null }) {
  const time = messageTime(at);
  return (
    <View style={{ flexDirection: "row", alignItems: "baseline", gap: space[2] }}>
      <Txt weight="semibold">{name}</Txt>
      {time ? <Txt tone="subtle" size="sm">{time}</Txt> : null}
    </View>
  );
}

function Meta({ name, at }: { name: string; at?: string | null }) {
  const time = messageTime(at);
  return <Txt tone="subtle" size="xs">{time ? `${name} · ${time}` : name}</Txt>;
}

// A plain line of small grey text, as in ChatGPT and Grok: no bubble.
function Event({ children }: { children: ReactNode }) {
  return (
    <View style={{ paddingHorizontal: space[3], paddingVertical: space[1] }}>
      <Txt tone="subtle" size="sm" style={{ textAlign: "center" }}>{children}</Txt>
    </View>
  );
}

function Tag({ children, strong }: { children: ReactNode; strong?: boolean }) {
  const c = usePalette();
  return (
    <View style={{
      borderRadius: radius.full, backgroundColor: strong ? c.surfaceSelected : c.surfaceSunken,
      paddingHorizontal: space[2], paddingVertical: 2,
    }}>
      <Txt size="xs" tone={strong ? "default" : "muted"} weight={strong ? "medium" : "regular"}>{children}</Txt>
    </View>
  );
}

function TrustCard({ card, text }: { card: TimelineTrustCard; text: string }) {
  const c = usePalette();
  const firewall = card.variant === "firewall";
  return (
    <View style={{
      borderWidth: 1, borderRadius: radius.lg, padding: space[4], gap: space[2],
      borderColor: firewall ? c.warningBorder : c.border, backgroundColor: firewall ? c.warningBg : c.surfaceSunken,
    }}>
      <View style={{ flexDirection: "row", justifyContent: "space-between", gap: space[2] }}>
        <Txt weight="semibold" style={{ flex: 1 }}>{card.title}</Txt>
        <Txt size="xs" tone={firewall ? "warning" : "muted"}>{card.badge}</Txt>
      </View>
      <Txt size="md">{text}</Txt>
      {card.details.map((d, i) => <Txt key={i} size="sm" tone="muted">{`• ${d}`}</Txt>)}
    </View>
  );
}

// The answer text, then its sources: "N sources" opens the numbered list,
// and a marker in the text opens it at that source.
function CitedAnswer({ text, reading = true }: { text: string; reading?: boolean }) {
  const c = usePalette();
  const sources = answerSources(text);
  const [open, setOpen] = useState(false);
  const [cited, setCited] = useState<number | null>(null);
  const urls = sources.map((s) => s.url);
  return (
    <View style={{ gap: space[3] }}>
      <Markdown text={text} reading={reading} citations={urls}
        onCite={(index) => { setOpen(true); setCited(index); }} />
      {sources.length > 0 ? (
        <Pressable accessibilityRole="button" accessibilityState={{ expanded: open }}
          onPress={() => { setOpen((o) => !o); setCited(null); }}
          style={{ alignSelf: "flex-start", flexDirection: "row", alignItems: "center", gap: space[2], minHeight: 36,
            borderRadius: radius.full, backgroundColor: c.sourceChipBg, paddingHorizontal: space[3] }}>
          <View style={{ flexDirection: "row" }}>
            {sources.slice(0, 3).map((s, i) => (
              <View key={s.url} style={{
                width: 18, height: 18, borderRadius: 9, marginLeft: i ? -5 : 0, alignItems: "center", justifyContent: "center",
                backgroundColor: c.surface, borderWidth: 1, borderColor: c.border,
              }}>
                <Txt size="2xs" weight="medium">{s.site.charAt(0).toUpperCase()}</Txt>
              </View>
            ))}
          </View>
          <Txt size="sm" style={{ color: c.sourceChipText }}>
            {sources.length === 1 ? "1 source" : `${sources.length} sources`}
          </Txt>
        </Pressable>
      ) : null}
      {open ? (
        <View style={{ gap: space[1] }}>
          {sources.map((s, i) => (
            <Pressable key={s.url} accessibilityRole="link" onPress={() => void Linking.openURL(s.url)}
              accessibilityLabel={`Source ${i + 1}: ${s.title}, ${s.site}`}
              style={({ pressed }) => ({
                padding: space[3], borderRadius: radius.md, gap: 2,
                backgroundColor: cited === i ? c.highlight : pressed ? c.surfaceHover : "transparent",
                borderWidth: cited === i ? 1 : 0, borderColor: c.highlightBorder,
              })}>
              <Txt size="xs" tone="subtle">{`${i + 1}  ${s.site}`}</Txt>
              <Txt size="md" numberOfLines={2}>{s.title}</Txt>
            </Pressable>
          ))}
        </View>
      ) : null}
    </View>
  );
}
