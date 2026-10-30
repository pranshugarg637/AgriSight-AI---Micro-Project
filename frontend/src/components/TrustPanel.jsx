import { useState } from "react";
import { useTranslation } from "react-i18next";

const BADGE = { verified: "badge--high", partly_verified: "badge--low", not_enough_evidence: "badge--unreliable" };

/**
 * Why the farmer can (or cannot yet) trust the written answer: a trust badge,
 * plain-language reasons, which sources back each kept statement, how many
 * statements were removed and why, and feedback buttons.
 */
export default function TrustPanel({ trust, sources = [], onFeedback, showRemoved = false }) {
  const { t } = useTranslation();
  const [sent, setSent] = useState(null);
  if (!trust) return null;
  const removed = trust.removed_claims || [];
  const claims = trust.claims || [];

  async function send(kind) {
    setSent(kind);
    try {
      await onFeedback?.(kind);
    } catch {
      /* feedback is best effort */
    }
  }

  return (
    <div className="trust" aria-label={t("trust.title")}>
      <p>
        <span className={`badge ${BADGE[trust.level] || ""}`}>
          {t(`trust.level.${trust.level}`, { n: trust.verified_sources || 0 })}
        </span>{" "}
        {trust.mode === "shared_only" && <span className="badge badge--low">{t("trust.mode.shared_only")}</span>}
      </p>
      {trust.why?.length > 0 && (
        <details>
          <summary>{t("trust.whySeeing")}</summary>
          <ul className="muted">
            {[...new Set(trust.why)].map((w) => (
              <li key={w}>{t(`trust.why.${w}`, { defaultValue: w })}</li>
            ))}
          </ul>
        </details>
      )}
      {claims.length > 0 && sources.length > 0 && (
        <details>
          <summary>{t("trust.claimSources")}</summary>
          <ul className="muted">
            {claims.map((c, i) => (
              <li key={i}>
                {c.text}{" "}
                {c.sources?.map((n) => (
                  <a key={n} href={`#source-${n}`} className="trust__src">
                    [{n}]
                  </a>
                ))}
              </li>
            ))}
          </ul>
        </details>
      )}
      {removed.length > 0 && (
        <details>
          <summary>{t("trust.removed", { count: removed.length })}</summary>
          {showRemoved ? (
            <ul className="muted">
              {removed.map((r, i) => (
                <li key={i}>
                  “{r.text}” — {t(`trust.reason.${String(r.reason).split(":")[0]}`, { defaultValue: r.reason })}
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">{t("trust.removedExplain")}</p>
          )}
        </details>
      )}
      {onFeedback && (
        <div className="timeline__actions" role="group" aria-label={t("trust.feedback")}>
          {sent ? (
            <span className="muted" role="status">
              {t("trust.thanks")}
            </span>
          ) : (
            <>
              <button type="button" className="btn btn--ghost" onClick={() => send("helped")}>
                👍 {t("trust.helped")}
              </button>
              <button type="button" className="btn btn--ghost" onClick={() => send("not_helped")}>
                👎 {t("trust.notHelped")}
              </button>
              <button type="button" className="btn btn--ghost" onClick={() => send("wrong_disease")}>
                ⚠️ {t("trust.wrongDisease")}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
