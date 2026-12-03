// The app's addresses. The web app shows them in the address bar, and the
// mobile apps open the same paths from links (universal and app links) and
// from notifications, so one link works everywhere.
//
// Paths carry only opaque ids, never a name, fact or document detail: URLs
// end up in history, logs and screenshots (personal-agent Requirement 24).

export const PRACTICE_TABS = [
  "inbox", "agent", "legal_agents", "conversations", "connections", "referrals", "billing", "team",
] as const;
export type PracticeTab = (typeof PRACTICE_TABS)[number];

export type AppRoute =
  | { name: "home" }
  | { name: "matter"; matterId: string }
  | { name: "lawyers" }
  | { name: "notifications" }
  | { name: "memory" }
  | { name: "usage" }
  | { name: "account" }
  | { name: "operator" }
  | { name: "practice"; tab: PracticeTab }
  | { name: "invite"; inviteId: string };

// Ids the API issues: letters, digits, dashes and underscores.
const ID = /^[A-Za-z0-9_-]{1,128}$/;

const slug = (tab: PracticeTab) => tab.replace(/_/g, "-");

const PAGES: Record<string, AppRoute> = {
  "": { name: "home" },
  lawyers: { name: "lawyers" },
  notifications: { name: "notifications" },
  memory: { name: "memory" },
  usage: { name: "usage" },
  // The person's private handle. /account is its older address.
  handle: { name: "account" },
  account: { name: "account" },
  operator: { name: "operator" },
};

/** The route for a path, or null when the path is not one of the app's own. */
export function parseRoute(pathname: string): AppRoute | null {
  const parts = pathname.replace(/\/+$/, "").split("/").slice(1).map(decodeURIComponentSafe);
  if (parts.some((p) => p === null)) return null;
  const [first = "", second, ...rest] = parts as string[];
  if (rest.length) return null;
  if (second === undefined && first in PAGES) return PAGES[first];
  if (first === "m" && second && ID.test(second)) return { name: "matter", matterId: second };
  if (first === "invite" && second && ID.test(second)) return { name: "invite", inviteId: second };
  if (first === "practice") {
    if (second === undefined) return { name: "practice", tab: "inbox" };
    const tab = PRACTICE_TABS.find((t) => slug(t) === second);
    return tab ? { name: "practice", tab } : null;
  }
  return null;
}

/** The path for a route; parseRoute(routePath(r)) gives r back. */
export function routePath(route: AppRoute): string {
  switch (route.name) {
    case "home": return "/";
    case "matter": return `/m/${encodeURIComponent(route.matterId)}`;
    case "invite": return `/invite/${encodeURIComponent(route.inviteId)}`;
    case "practice": return route.tab === "inbox" ? "/practice" : `/practice/${slug(route.tab)}`;
    case "account": return "/handle";
    default: return `/${route.name}`;
  }
}

function decodeURIComponentSafe(part: string): string | null {
  try { return decodeURIComponent(part); } catch { return null; }
}
