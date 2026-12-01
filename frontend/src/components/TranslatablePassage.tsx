// Quoted law passages and document readings with on-demand translation
// (.kiro/drafts/multilingual, Requirements 7.1, 7.2, 11.1, 11.7).
//
// - Quoted law passages (`kind="law"`) ALWAYS keep the original passage visible
//   unchanged; any translation is shown alongside it and explicitly labelled as
//   an explanation, not the law's text.
// - Document readings (`kind="document"`) show the TranslateMenu when
//   TranslationContext is enabled, with "Show original" to switch back without
//   re-translating.
// - Never used on text that is shared, quoted for consent, or approved.
import { useT } from "../i18n/i18n";
import { languageName, useMessageTranslation, useTranslationScope } from "../lib/translation";
import { TranslateMenu } from "./TranslateMenu";

export function TranslatablePassage({
  text,
  kind,
  className = "gr-quote",
  quoted = false,
}: {
  text: string;
  kind: "law" | "document";
  className?: string;
  quoted?: boolean;
}) {
  const t = useT();
  const scope = useTranslationScope();
  const translation = useMessageTranslation(text, false);
  const tr = translation.state;
  const canTranslate = scope.enabled && Boolean(scope.matterId) && scope.languages.length > 0;
  const isTranslated = tr.state === "translated" && !tr.same;
  const wrap = (value: string) => (quoted ? `“${value}”` : value);

  const menu = canTranslate ? (
    <TranslateMenu
      languages={scope.languages}
      shownIn={tr.state === "translated" ? tr.target : null}
      active={isTranslated}
      from={tr.state === "translated" ? tr.from : null}
      onPick={translation.translate}
      onOriginal={translation.showOriginal}
    />
  ) : null;

  return (
    <div className="passage-wrap">
      <div className="passage-row">
        {kind === "document" && tr.state === "translating" ? (
          <div className="translating" role="status">
            <p className="translate-note">{t("translate.translating", { language: languageName(tr.target) })}</p>
            <span className="skeleton-line" />
            <span className="skeleton-line short" />
          </div>
        ) : (
          <blockquote
            className={className}
            dir="auto"
            lang={kind === "document" && isTranslated ? tr.target : undefined}
          >
            {wrap(kind === "document" && isTranslated ? tr.text : text)}
          </blockquote>
        )}
        {menu && <span className="passage-actions">{menu}</span>}
      </div>

      {kind === "law" && tr.state === "translating" && (
        <div className="translating source-explanation" role="status">
          <p className="translate-note">{t("translate.translating", { language: languageName(tr.target) })}</p>
          <span className="skeleton-line" />
          <span className="skeleton-line short" />
        </div>
      )}

      {kind === "law" && isTranslated && (
        <div className="source-explanation" role="note" lang={tr.target}>
          <p className="translate-note">
            {tr.from
              ? t("translate.sourceExplanationFrom", { language: languageName(tr.from) })
              : t("translate.sourceExplanation")}
            {" · "}
            <button type="button" className="link-btn" onClick={translation.showOriginal}>
              {t("translate.showOriginal")}
            </button>
          </p>
          <p className="source-explanation-text" dir="auto">{tr.text}</p>
        </div>
      )}

      {kind === "document" && tr.state === "translated" && (
        <p className="translate-note">
          {tr.same
            ? t("translate.sameLanguage", { language: languageName(tr.target) })
            : tr.from
              ? t("translate.translatedFrom", { language: languageName(tr.from) })
              : t("translate.translatedBy")}
          {!tr.same && (
            <>
              {" · "}
              <button type="button" className="link-btn" onClick={translation.showOriginal}>
                {t("translate.showOriginal")}
              </button>
            </>
          )}
        </p>
      )}

      {kind === "law" && tr.state === "translated" && tr.same && (
        <p className="translate-note">{t("translate.sameLanguage", { language: languageName(tr.target) })}</p>
      )}

      {tr.state === "failed" && (
        <p className="translate-note" role="status">{t("translate.failed")}</p>
      )}
    </div>
  );
}
