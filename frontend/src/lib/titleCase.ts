// Title Case is an English convention: other interface languages keep their own
// capitalisation, as written in their catalogue (.kiro/drafts/multilingual, R4.4).
import { titleCase as coreTitleCase } from "@recourse/core/titleCase";
import { getLanguage } from "../i18n/i18n";

export function titleCase(text: string): string {
  return coreTitleCase(text, getLanguage());
}
