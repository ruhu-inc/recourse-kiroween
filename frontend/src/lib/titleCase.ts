// Title Case for labels and headings above a group ("Confirmed Facts to Share",
// "Date of Birth"). Small words stay lowercase unless they come first or last;
// each part of a hyphenated word is capitalised ("Non-Binding"); words that
// already carry capitals or digits ("ID", "UK", "@handle", "2FA") are kept.
// CSS `text-transform: capitalize` can't do this: it would give "Facts To Share".
// Title Case is an English convention: other interface languages keep their own
// capitalisation, as written in their catalogue (.kiro/drafts/multilingual, R4.4).
import { getLanguage } from "../i18n/i18n";

const SMALL = new Set([
  "a", "an", "and", "as", "at", "but", "by", "for", "from", "in", "into", "nor",
  "of", "on", "or", "per", "the", "to", "via", "vs", "with",
]);

function capitalise(part: string): string {
  if (!part || /[A-Z0-9@]/.test(part.slice(1)) || /^[^a-z]/.test(part)) return part;
  return part.charAt(0).toUpperCase() + part.slice(1);
}

export function titleCase(text: string): string {
  if (getLanguage() !== "en") return text;
  const words = text.trim().split(/\s+/);
  return words.map((word, index) => {
    const lower = word.toLowerCase();
    const edge = index === 0 || index === words.length - 1;
    if (!edge && SMALL.has(lower) && word === lower) return lower;
    return word.split("-").map(capitalise).join("-");
  }).join(" ");
}
