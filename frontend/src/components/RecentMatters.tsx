// Under the home message box: the three most recent matters, each with the
// one thing that is waiting ("2 details to confirm", "Confirm where it's
// happening") so a returning person can pick up without opening Chats. The
// rest stay in the Chats list in the sidebar.
import { useEffect, useState } from "react";
import { ChevronRight } from "lucide-react";
import { formatDate, t, useT } from "../i18n/i18n";
import { api, type MatterItem } from "../lib/api";
import { matterTitle } from "../lib/matters";

export const RECENT_MATTER_COUNT = 3;

export function recentMatters(matters: readonly MatterItem[], count = RECENT_MATTER_COUNT): MatterItem[] {
  return [...matters]
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
    .slice(0, count);
}

// The one state a row shows. Details to confirm come first: nothing is used
// until they are answered.
export function matterState(m: Pick<MatterItem, "jurisdiction">, openQuestions: number | null): { text: string; needsYou: boolean } {
  if (openQuestions && openQuestions > 0) {
    return { text: t("matters.detailsToConfirm", { count: openQuestions }), needsYou: true };
  }
  if (!m.jurisdiction) return { text: t("matters.confirmWhere"), needsYou: true };
  return { text: m.jurisdiction, needsYou: false };
}

export function startedOn(iso: string, now = new Date()): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((day(now) - day(date)) / 86_400_000);
  if (days === 0) return t("matters.startedToday");
  if (days === 1) return t("matters.startedYesterday");
  return t("matters.startedOn", {
    date: formatDate(date, {
      day: "numeric", month: "short", ...(date.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }),
    }),
  });
}

export function RecentMatters({ matters, onOpen }: {
  matters: readonly MatterItem[];
  onOpen: (id: string) => void;
}) {
  const tr = useT();
  const recent = recentMatters(matters);
  const ids = recent.map((m) => m.id).join(",");
  // Open questions per matter. A matter whose summary can't be read just
  // shows its place; the row still opens.
  const [counts, setCounts] = useState<Record<string, number | null>>({});

  useEffect(() => {
    let live = true;
    for (const m of recent) {
      api.summary(m.id)
        .then((s) => { if (live) setCounts((c) => ({ ...c, [m.id]: s.open_questions.length })); })
        .catch(() => { if (live) setCounts((c) => ({ ...c, [m.id]: null })); });
    }
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ids]);

  if (recent.length === 0) return null;
  const more = matters.length - recent.length;
  return (
    <section className="recent-matters" aria-labelledby="recent-matters-title">
      <h2 id="recent-matters-title" className="recent-matters-title">{tr("matters.recentChats")}</h2>
      <ul className="recent-matters-list">
        {recent.map((m) => {
          const state = matterState(m, counts[m.id] ?? null);
          return (
            <li key={m.id}>
              <button type="button" className="recent-matter" onClick={() => onOpen(m.id)}>
                <span className="recent-matter-text">
                  <span className="recent-matter-title" dir="auto">{matterTitle(m)}</span>
                  <span className="recent-matter-meta">
                    <span className={state.needsYou ? "recent-matter-state needs-you" : "recent-matter-state"}>{state.text}</span>
                    <span aria-hidden="true"> · </span>
                    <span>{startedOn(m.created_at)}</span>
                  </span>
                </span>
                <ChevronRight size={16} aria-hidden="true" className="recent-matter-go flip-rtl" />
              </button>
            </li>
          );
        })}
      </ul>
      {more > 0 && <p className="recent-matters-more">
        {tr("matters.moreChats", { count: more })}
      </p>}
    </section>
  );
}
