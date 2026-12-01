// Deep-link and content-free push notification routing matching packages/core/src/routes.ts.
//
// Invariants (Requirements 4.1, 4.2, 10.4, 11.2, 11.5):
// - Only opaque ids are read; query strings and fragments are never read for
//   names, facts, document details, or message text.
// - Routes not yet built in the mobile app resolve to `/not-in-app` so the user
//   lands on the "Not in the App Yet" screen rather than an empty or broken view.
// - Tapping a link or notification only navigates; it never grants consent or
//   approves anything.
import { parseRoute, routePath, type AppRoute } from "@recourse/core/routes";

const MOBILE_SUPPORTED_ROUTES = new Set<AppRoute["name"]>([
  "home",
  "matter",
  "lawyers",
  "notifications",
  "memory",
  "account",
]);

const OPAQUE_ID = /^[A-Za-z0-9_-]{1,128}$/;

export interface ResolvedDeepLink {
  route: AppRoute;
  href: string;
  supportedInApp: boolean;
}

/**
 * Parses an incoming universal link (`https://...`), Android App Link, or
 * custom-scheme URL (`recourse://...`) into a safe mobile route.
 * Returns null if the URL does not match any Recourse route.
 */
export function resolveDeepLink(rawUrl: string): ResolvedDeepLink | null {
  if (!rawUrl || typeof rawUrl !== "string") return null;
  let pathname: string;
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol === "recourse:") {
      // Custom scheme: `recourse://m/123` has host="m", pathname="/123".
      const combined = `/${parsed.host}${parsed.pathname}`.replace(/\/+/g, "/");
      pathname = combined === "/" ? "/" : combined;
    } else if (parsed.protocol === "https:" || parsed.protocol === "http:") {
      pathname = parsed.pathname || "/";
    } else {
      return null;
    }
  } catch {
    if (!rawUrl.startsWith("/")) return null;
    pathname = rawUrl.split("?")[0].split("#")[0];
  }

  const route = parseRoute(pathname);
  if (!route) return null;
  const supportedInApp = MOBILE_SUPPORTED_ROUTES.has(route.name);
  return {
    route,
    href: supportedInApp ? routePath(route) : "/+not-found",
    supportedInApp,
  };
}

/**
 * Resolves a content-free push notification payload `{ kind, id }` into an
 * internal route. Ignores any non-opaque or extra content fields.
 */
export function resolvePushPayload(payload: unknown): ResolvedDeepLink | null {
  if (!payload || typeof payload !== "object") return null;
  const record = payload as Record<string, unknown>;
  const kind = typeof record.kind === "string" ? record.kind : "";
  const id = typeof record.id === "string" ? record.id : "";

  if (kind === "matter" && OPAQUE_ID.test(id)) {
    const route: AppRoute = { name: "matter", matterId: id };
    return { route, href: routePath(route), supportedInApp: true };
  }
  if (kind === "notification" || kind === "notifications") {
    const route: AppRoute = { name: "notifications" };
    return { route, href: routePath(route), supportedInApp: true };
  }
  if (kind === "lawyers") {
    const route: AppRoute = { name: "lawyers" };
    return { route, href: routePath(route), supportedInApp: true };
  }
  return null;
}
