import { useState } from "react";
import { useTranslation } from "react-i18next";
import { getProviderHealth } from "../api/account";

/**
 * Admin: live status of external providers (weather, OpenStreetMap search,
 * geocoding), the ML service and Ollama. Runs only when the admin presses the
 * button, because every check makes a real request.
 */
export default function ProviderHealthCard({ load = getProviderHealth }) {
  const { t } = useTranslation();
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      setData(await load());
    } catch {
      setError(t("account.loadFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="acct-card" aria-label={t("providers.title")}>
      <h2>{t("providers.title")}</h2>
      <p className="muted">{t("providers.explain")}</p>
      <button type="button" className="btn" onClick={run} disabled={busy}>
        {busy ? t("common.pleaseWait") : t("providers.check")}
      </button>
      {error && <p role="alert">{error}</p>}
      {data && (
        <>
          <table className="table">
            <thead>
              <tr>
                <th>{t("providers.name")}</th>
                <th>{t("providers.status")}</th>
                <th>{t("providers.latency")}</th>
                <th>{t("providers.detail")}</th>
              </tr>
            </thead>
            <tbody>
              {data.results.map((r) => (
                <tr key={r.name}>
                  <td>
                    {r.name} <span className="muted">({r.kind})</span>
                  </td>
                  <td>
                    <span className={`badge ${r.ok ? "badge--high" : "badge--unreliable"}`}>{r.ok ? t("providers.ok") : r.reason}</span>
                  </td>
                  <td className="mono">{r.latency_ms} ms</td>
                  <td className="muted">{r.ok ? r.detail : t(`providers.reason.${r.reason}`, { defaultValue: r.detail || r.reason })}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.warnings?.map((w) => (
            <p key={w} className="muted" role="note">
              ⚠️ {w}
            </p>
          ))}
          <p className="muted">{t("providers.checkedAt", { time: new Date(data.checked_at).toLocaleString() })}</p>
        </>
      )}
    </section>
  );
}
