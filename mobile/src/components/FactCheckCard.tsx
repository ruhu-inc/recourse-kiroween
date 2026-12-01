// Above the message box: the details your agent noted from what you wrote,
// asked one at a time ("Is this right?"), worded exactly as on the web
// (packages/core/src/factCheck.ts). Nothing is used or shared until you
// confirm it. After a run of two or more, it ends on a summary.
import { useEffect, useState } from "react";
import { Pressable, View } from "react-native";
import type { FactView } from "@recourse/core/api";
import { ANSWER_TEXT, factCheckOptions, factCheckTitle, type Answer, type Choice } from "@recourse/core/factCheck";
import { FACT_GROUP_LABELS, groupFacts } from "@recourse/core/factGroups";
import { factLabel } from "@recourse/core/factLabels";
import { titleCase } from "@recourse/core/titleCase";
import { Button, Card, Txt } from "./ui";
import { radius, space, TOUCH, usePalette } from "@/theme";

export function FactCheckCard({ facts, agentName, onConfirm, onReject, onReview }: {
  facts: FactView[];
  agentName: string;
  onConfirm: (fact: FactView) => Promise<void>;
  onReject: (fact: FactView) => Promise<void>;
  onReview?: () => void;
}) {
  const c = usePalette();
  const [skipped, setSkipped] = useState<Set<string>>(() => new Set());
  const [seen, setSeen] = useState<Set<string>>(() => new Set(facts.map((f) => f.id)));
  const [answers, setAnswers] = useState<Answer[]>([]);
  const [choice, setChoice] = useState<Choice | null>(null);
  const [busy, setBusy] = useState(false);
  const [hidden, setHidden] = useState(false);

  // Where this is happening comes first: everything else depends on it.
  const queue = facts
    .filter((f) => !skipped.has(f.id))
    .sort((a, b) => Number(b.key === "jurisdiction") - Number(a.key === "jurisdiction"));
  const fact = queue[0];
  const total = Math.max(seen.size, queue.length);
  const position = Math.max(1, total - queue.length + 1);

  // New details from a later message join this run, or start a new one.
  useEffect(() => {
    const fresh = facts.filter((f) => !seen.has(f.id) && !skipped.has(f.id));
    if (fresh.length === 0) return;
    const runOver = !facts.some((f) => seen.has(f.id) && !skipped.has(f.id));
    if (runOver) {
      setSeen(new Set(fresh.map((f) => f.id)));
      setAnswers([]);
      setHidden(false);
    } else {
      setSeen((prev) => new Set([...prev, ...fresh.map((f) => f.id)]));
    }
  }, [facts, seen, skipped]);
  useEffect(() => { setChoice(null); }, [fact?.id]);

  if (hidden) return null;
  if (!fact) {
    return answers.length >= 2
      ? <Summary answers={answers} agentName={agentName} onReview={onReview} onDone={() => setHidden(true)} />
      : null;
  }
  const options = factCheckOptions(fact, agentName, "in this chat's Facts");

  async function next() {
    if (!fact || !choice || busy) return;
    const answered = { fact, choice };
    if (choice === "skip") {
      setAnswers((prev) => [...prev, answered]);
      setSkipped((prev) => new Set(prev).add(fact.id));
      return;
    }
    setBusy(true);
    try {
      await (choice === "confirm" ? onConfirm(fact) : onReject(fact));
      setAnswers((prev) => [...prev, answered]);
    } catch {
      // Not saved: the question stays, and the screen shows what went wrong.
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <View style={{ flexDirection: "row", alignItems: "center", gap: space[2] }}>
        <Txt weight="semibold" size="lg" accessibilityRole="header" style={{ flex: 1 }}>{factCheckTitle(fact)}</Txt>
        <Txt tone="subtle" size="sm" accessibilityLabel={`Question ${position} of ${total}`}>{`${position}/${total}`}</Txt>
        <Button variant="link" label="Later" accessibilityLabel="Check these later" onPress={() => setHidden(true)} />
      </View>
      <View style={{ gap: 2 }}>
        <Txt tone="muted" size="sm">{titleCase(factLabel(fact.key))}</Txt>
        <Txt weight="medium" size="lg">{fact.value}</Txt>
        {fact.source_quote ? <Txt tone="subtle" size="sm">{`You wrote: “${fact.source_quote}”`}</Txt> : null}
      </View>
      <View accessibilityRole="radiogroup" style={{ gap: space[2] }}>
        {options.map((option) => {
          const selected = choice === option.id;
          return (
            <Pressable key={option.id} accessibilityRole="radio" accessibilityState={{ checked: selected, disabled: busy }}
              disabled={busy} onPress={() => setChoice(option.id)}
              style={{
                minHeight: TOUCH, borderWidth: selected ? 2 : 1, borderColor: selected ? c.selected : c.border,
                borderRadius: radius.md, paddingHorizontal: space[3], paddingVertical: space[2], gap: 2, justifyContent: "center",
              }}>
              <Txt weight={selected ? "medium" : "regular"}>{option.label}</Txt>
              {selected ? <Txt tone="muted" size="sm">{option.detail}</Txt> : null}
            </Pressable>
          );
        })}
      </View>
      <Txt tone="subtle" size="sm">Nothing is used or shared until you confirm it.</Txt>
      <Button label={busy ? "Saving…" : "Continue"} disabled={!choice || busy} onPress={() => void next()} />
    </Card>
  );
}

function Summary({ answers, agentName, onReview, onDone }: {
  answers: Answer[]; agentName: string; onReview?: () => void; onDone: () => void;
}) {
  const groups = groupFacts(answers, (a) => a.fact.key);
  const confirmed = answers.filter((a) => a.choice === "confirm").length;
  return (
    <Card>
      <View style={{ flexDirection: "row", alignItems: "center", gap: space[2] }}>
        <Txt weight="semibold" size="lg" accessibilityRole="header" style={{ flex: 1 }}>Does everything look right?</Txt>
        <Txt tone="subtle" size="sm">{`${confirmed} of ${answers.length} confirmed`}</Txt>
      </View>
      {groups.map(({ group, items }) => {
        const label = FACT_GROUP_LABELS[group];
        return (
          <View key={group} style={{ gap: space[1.5] }}>
            <View style={{ flexDirection: "row", alignItems: "center" }}>
              <Txt weight="medium" style={{ flex: 1 }}>{titleCase(label)}</Txt>
              {onReview ? <Button variant="link" label="Edit" accessibilityLabel={`Edit ${label} in Facts`} onPress={onReview} /> : null}
            </View>
            {items.map(({ fact, choice }) => (
              <View key={fact.id}>
                <Txt tone="muted" size="sm">{titleCase(factLabel(fact.key))}</Txt>
                <Txt>{fact.value}</Txt>
                <Txt tone={choice === "confirm" ? "success" : "subtle"} size="sm">{ANSWER_TEXT[choice]}</Txt>
              </View>
            ))}
          </View>
        );
      })}
      <Txt tone="subtle" size="sm">
        {`Your answers are saved. ${agentName} uses only what you confirmed; anything left for later stays in Facts.`}
      </Txt>
      <Button label="Looks Right" onPress={onDone} />
    </Card>
  );
}
