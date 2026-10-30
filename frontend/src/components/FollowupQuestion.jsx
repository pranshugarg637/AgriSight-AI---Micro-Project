import { useState } from "react";
import { useTranslation } from "react-i18next";
import ExplanationSections from "./ExplanationSections";
import TrustPanel from "./TrustPanel";
import SourcesList from "./SourcesList";

/**
 * "Ask a question about this result." The answer goes through the same
 * trust-first gates as the main answer, so it can say "not enough evidence".
 */
export default function FollowupQuestion({ candidates, ask }) {
  const { t } = useTranslation();
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState(null);
  const [error, setError] = useState(null);
  if (!candidates?.length || !ask) return null;

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setAnswer(await ask(question.trim(), candidates.map((c) => ({ class_key: c.class_key, probability: c.probability }))));
    } catch {
      setError(t("followup.failed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="diagnosis-card__section" aria-label={t("followup.title")}>
      <h3 className="explanation__title">{t("followup.title")}</h3>
      <form className="acct-form" onSubmit={submit}>
        <label>
          {t("followup.label")}
          <input value={question} maxLength={300} onChange={(e) => setQuestion(e.target.value)} placeholder={t("followup.placeholder")} />
        </label>
        <button type="submit" className="btn" disabled={busy || question.trim().length < 2}>
          {busy ? t("common.pleaseWait") : t("followup.ask")}
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {answer && (
        <>
          <TrustPanel trust={answer.trust} sources={answer.sources} />
          <ExplanationSections explanation={answer.explanation} retrievalStatus={answer.retrieval_status} />
          <SourcesList sources={answer.sources} retrievalStatus={answer.retrieval_status} />
        </>
      )}
    </section>
  );
}
