// Heterogeneous transcript (Grok Bot pattern): conversation, system events and
// (later) interactive widgets share one timeline. Each item is typed so we can
// render agent/user/system/review events distinctly but in one stream.

export type TimelineItem =
  | { kind: "user"; text: string }
  | { kind: "agent"; text: string }
  | { kind: "system"; text: string }
  | { kind: "review"; text: string; reviewer: string }
  | { kind: "peer"; text: string; sender: string; provenance: string | null };

export function MatterTimeline({ items }: { items: TimelineItem[] }) {
  return (
    <div className="timeline">
      {items.map((item, i) => {
        switch (item.kind) {
          case "user":
            return (
              <div key={i} className="msg msg-user">
                {item.text}
              </div>
            );
          case "agent":
            return (
              <div key={i} className="msg msg-agent">
                {item.text}
              </div>
            );
          case "peer":
            return (
              <div key={i} className="msg msg-peer">
                <div className="msg-peer-head">
                  {item.sender}
                  {item.provenance === "automated_policy" && (
                    <span className="provenance-tag">automated under policy</span>
                  )}
                </div>
                {item.text}
              </div>
            );
          case "review":
            return (
              <div key={i} className="event event-review">
                Lawyer review ({item.reviewer}): {item.text}
              </div>
            );
          case "system":
          default:
            return (
              <div key={i} className="event event-system">
                {item.text}
              </div>
            );
        }
      })}
    </div>
  );
}
