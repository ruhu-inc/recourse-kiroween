// The web sources an answer cites: every Markdown link to an http(s) page,
// once each, in the order they appear. Links with credentials in them, and
// in-page links, are not sources.

export interface AnswerSource {
  url: string;
  title: string;
  site: string;
}

const LINK = /\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g;

export function siteOf(url: string): string | null {
  try {
    const parsed = new URL(url);
    if (!["https:", "http:"].includes(parsed.protocol) || parsed.username || parsed.password) return null;
    return parsed.hostname.replace(/^www\./, "");
  } catch {
    return null;
  }
}

// The only links an answer may open: http(s) pages without credentials, and
// in-page references (#...). Anything else renders as plain text.
export function safeLink(url: string): string | undefined {
  if (url.startsWith("#")) return url;
  try {
    const parsed = new URL(url);
    if (["https:", "http:"].includes(parsed.protocol) && !parsed.username && !parsed.password) {
      return url;
    }
  } catch {
    // Generated links must identify a web source or an in-page reference.
  }
  return undefined;
}

export function answerSources(text: string): AnswerSource[] {
  const seen = new Set<string>();
  const sources: AnswerSource[] = [];
  for (const [, label, url] of Array.from(text.matchAll(LINK))) {
    const site = siteOf(url);
    if (!site || seen.has(url)) continue;
    seen.add(url);
    const title = label.replace(/[*_`]/g, "").trim() || site;
    sources.push({ url, title, site });
  }
  return sources;
}
