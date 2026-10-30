import { useTranslation } from "react-i18next";
import "./SourcesList.css";

export default function SourcesList({ sources, retrievalStatus }) {
  const { t } = useTranslation();
  if (retrievalStatus === "knowledge_base_empty") {
    return (
      <div className="sources sources--empty">
        <h3 className="sources__title">{t("sources.title")}</h3>
        <p>{t("sources.kbEmpty")}</p>
      </div>
    );
  }

  if (!sources || sources.length === 0) {
    return (
      <div className="sources sources--empty">
        <h3 className="sources__title">{t("sources.title")}</h3>
        <p>{t("sources.none")}</p>
      </div>
    );
  }

  return (
    <div className="sources">
      <h3 className="sources__title">{t("sources.title")}</h3>
      <ul className="sources__list">
        {sources.map((source, i) => (
          <li key={i} id={`source-${i + 1}`} className="sources__card">
            <div className="sources__card-header">
              <span className="sources__doc-title">
                <span className="mono">[{i + 1}]</span> {source.title}
              </span>
              <span className="sources__relevance mono">{t("sources.match", { percent: Math.round(source.relevance_score * 100) })}</span>
            </div>
            <div className="sources__meta">
              <span>{source.organization}</span>
              {source.page != null && <span>· {t("sources.page", { page: source.page })}</span>}
              {source.tier != null && (
                <span className={`badge ${source.tier === 1 ? "badge--high" : source.tier === 2 ? "badge--low" : "badge--unreliable"}`}>
                  {t(`sources.tier.${source.tier}`)}
                </span>
              )}
            </div>
            <p className="sources__excerpt">{source.excerpt}</p>
            {source.source_url && (
              <a href={source.source_url} target="_blank" rel="noopener noreferrer" className="sources__link">
                {t("sources.view")}
              </a>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
