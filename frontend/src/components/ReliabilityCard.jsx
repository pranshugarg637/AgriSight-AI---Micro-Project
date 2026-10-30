import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { getReliabilityReport } from "../api/account";

const pct = (v) => (v == null ? "—" : `${(v * 100).toFixed(1)}%`);
const num = (v) => (v == null ? "—" : v.toFixed(4));

/** Research dashboard: conformal coverage, Look-Check and risk-coverage (AURC) -- only from a real fit_all run. */
export default function ReliabilityCard({ load = getReliabilityReport }) {
  const { t } = useTranslation();
  const [rep, setRep] = useState(undefined);
  useEffect(() => {
    load()
      .then(setRep)
      .catch(() => setRep(null));
  }, [load]);
  if (rep === undefined) return null;
  return (
    <section className="acct-card" aria-label={t("rel.title")}>
      <h2>{t("rel.title")}</h2>
      {!rep ? (
        <p className="muted">
          {t("rel.empty")} <code className="mono">python -m app.calibration.fit_all --max-samples 2000</code>
        </p>
      ) : (
        <>
          <p className="muted">{t("rel.help")}</p>
          {rep.conformal && (
            <p>
              {t("rel.conformal", {
                target: pct(rep.conformal.fit?.target_coverage),
                coverage: pct(rep.conformal.test_class_conditional?.coverage),
                size: rep.conformal.test_class_conditional?.mean_set_size?.toFixed(2) ?? "—",
                minClass: pct(rep.conformal.test_class_conditional?.min_class_coverage),
              })}
            </p>
          )}
          {rep.look_check && (
            <p>
              {t("rel.look", {
                flagged: pct(rep.look_check.test_flag_rate),
                caught: pct(rep.look_check.test_share_of_errors_caught),
                n: rep.look_check.n_test,
              })}
            </p>
          )}
          {rep.risk_coverage_test && (
            <table className="table">
              <thead>
                <tr>
                  <th>{t("rel.signal")}</th>
                  <th>AURC</th>
                  <th>{t("rel.excess")}</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(rep.risk_coverage_test)
                  .filter(([, v]) => v && typeof v === "object" && "aurc" in v)
                  .sort((a, b) => a[1].aurc - b[1].aurc)
                  .map(([k, v]) => (
                    <tr key={k}>
                      <td>{k}</td>
                      <td className="mono">{num(v.aurc)}</td>
                      <td className="mono">{num(v.excess_aurc)}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          )}
          <p className="muted">{rep.conformal?.assumption}</p>
        </>
      )}
    </section>
  );
}
