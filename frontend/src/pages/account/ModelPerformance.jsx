import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import * as api from "../../api/account";
import ReliabilityCard from "../../components/ReliabilityCard";
import FieldPhotosCard from "../../components/FieldPhotosCard";
import {
  classRows,
  crops,
  weakestKeys,
  filterRows,
  sortRows,
  rowNormalize,
  subMatrix,
  intensity,
  compareRows,
  rowsToCsv,
  pct,
  hasQuestionSet,
  LOW_SUPPORT,
} from "./modelPerformance";

const COLUMNS = [
  ["crop", "crop"],
  ["disease", "disease"],
  ["precision", "precision"],
  ["recall", "recall"],
  ["f1", "f1"],
  ["support", "support"],
  ["tp", "tp"],
  ["fp", "fp"],
  ["fn", "fn"],
];

function download(name, blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Bar({ value }) {
  if (value == null) return null;
  return (
    <span className="mp-bar" aria-hidden="true">
      <span style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }} />
    </span>
  );
}

/**
 * Research dashboard: Model Performance. Shows a saved evaluation report --
 * summary metrics, class-wise precision/recall/F1/support (+ TP/FP/FN), the
 * confusion matrix and the biggest confusions -- and can compare two reports.
 * Read-only; numbers come only from files written by real evaluation runs.
 */
export default function ModelPerformance() {
  const { t } = useTranslation();
  const [list, setList] = useState(null);
  const [reportId, setReportId] = useState("");
  const [compareId, setCompareId] = useState("");
  const [report, setReport] = useState(null);
  const [other, setOther] = useState(null);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [crop, setCrop] = useState("");
  const [sort, setSort] = useState({ key: "f1", dir: "asc" });
  const [mode, setMode] = useState("count"); // count | percent
  const [logScale, setLogScale] = useState(false);
  const [matrixCrop, setMatrixCrop] = useState("");
  const [cell, setCell] = useState(null);
  const [samples, setSamples] = useState(null);
  const svgRef = useRef(null);

  useEffect(() => {
    api
      .listModelReports()
      .then((res) => {
        setList(res);
        const first = res.default_report_id || res.reports?.[0]?.report_id || "";
        setReportId(first);
      })
      .catch(() => setError(t("account.loadFailed")));
  }, [t]);

  useEffect(() => {
    if (!reportId) return;
    api
      .getModelReport(reportId)
      .then(setReport)
      .catch(() => setError(t("account.loadFailed")));
  }, [reportId, t]);

  useEffect(() => {
    if (!compareId) return;
    api
      .getModelReport(compareId)
      .then(setOther)
      .catch(() => setOther(null));
  }, [compareId]);

  const rows = useMemo(() => (report ? classRows(report) : []), [report]);
  const weak = useMemo(() => weakestKeys(rows, 5), [rows]);
  const deltas = useMemo(() => (other ? new Map(compareRows(rows, classRows(other)).map((d) => [d.key, d])) : null), [rows, other]);
  const shown = useMemo(() => sortRows(filterRows(rows, { search, crop }), sort.key, sort.dir), [rows, search, crop, sort]);

  const matrix = useMemo(() => {
    if (!report) return null;
    const idx = matrixCrop ? rows.filter((r) => r.crop === matrixCrop).map((r) => r.index) : rows.map((r) => r.index);
    const counts = subMatrix(report.confusion_matrix, idx);
    const values = mode === "percent" ? rowNormalize(counts) : counts;
    let maxOff = 0;
    values.forEach((row, i) => row.forEach((v, j) => i !== j && v > maxOff && (maxOff = v)));
    const maxDiag = Math.max(...values.map((row, i) => row[i]), 0);
    return { idx, counts, values, maxOff, maxDiag };
  }, [report, rows, matrixCrop, mode]);

  async function openCell(i, j) {
    const a = rows[matrix.idx[i]];
    const b = rows[matrix.idx[j]];
    setCell({ a, b, count: matrix.counts[i][j] });
    setSamples(null);
    if (!report.metadata?.has_samples || matrix.counts[i][j] === 0) return;
    try {
      setSamples(await api.getModelReportSamples(reportId, a.key, b.key));
    } catch {
      setSamples({ available: false, samples: [] });
    }
  }

  function exportSvg() {
    const svg = svgRef.current;
    if (!svg) return null;
    const clone = svg.cloneNode(true);
    const css = getComputedStyle(document.documentElement);
    // Resolve theme colours so the exported file looks the same outside the app.
    clone.querySelectorAll("[style]").forEach((el) => {
      el.setAttribute("style", el.getAttribute("style").replace(/var\((--[\w-]+)\)/g, (_, v) => css.getPropertyValue(v).trim() || "#888"));
    });
    clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    return new Blob([new XMLSerializer().serializeToString(clone)], { type: "image/svg+xml" });
  }

  function exportPng() {
    const blob = exportSvg();
    if (!blob) return;
    const svg = svgRef.current;
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      const scale = 2;
      const canvas = document.createElement("canvas");
      canvas.width = svg.viewBox.baseVal.width * scale;
      canvas.height = svg.viewBox.baseVal.height * scale;
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--surface").trim() || "#242f29";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      canvas.toBlob((png) => png && download(`confusion-matrix-${reportId}.png`, png));
    };
    img.src = url;
  }

  if (error) return <main className="acct-page" role="alert">{error}</main>;
  if (!list) return <main className="acct-page">{t("common.loading")}</main>;
  if (!list.reports?.length) {
    return (
      <main className="acct-page">
        <h1>{t("mp.title")}</h1>
        <div className="acct-card">
          <p>{t("mp.empty")}</p>
          <ol className="muted">
            <li>{t("mp.emptyStep1")}</li>
            <li>
              {t("mp.emptyStep2")} <code className="mono">python -m app.training.run_evaluation --save-predictions</code>
            </li>
            <li>{t("mp.emptyStep3")}</li>
          </ol>
        </div>
      </main>
    );
  }
  if (!report) return <main className="acct-page">{t("common.loading")}</main>;

  const meta = report.metadata || {};
  const labelOf = (r) => `${r.crop}: ${r.disease}`;
  const cellPx = matrixCrop ? 34 : 14;
  const labelW = matrixCrop ? 190 : 34;
  const n = matrix.idx.length;
  const size = labelW + n * cellPx + 4;

  return (
    <main className="acct-page mp">
      <h1>{t("mp.title")}</h1>

      <div className="acct-form">
        <label>
          {t("mp.report")}
          <select
            value={reportId}
            onChange={(e) => {
              setReport(null);
              setCell(null);
              setSamples(null);
              setReportId(e.target.value);
            }}
          >
            {list.reports.map((r) => (
              <option key={r.report_id} value={r.report_id}>
                {r.dataset_name || r.report_id} · {r.split} · v{r.model_version || "?"}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("mp.compareWith")}
          <select
            value={compareId}
            onChange={(e) => {
              setOther(null);
              setCompareId(e.target.value);
            }}
          >
            <option value="">{t("mp.noCompare")}</option>
            {list.reports
              .filter((r) => r.report_id !== reportId)
              .map((r) => (
                <option key={r.report_id} value={r.report_id}>
                  {r.dataset_name || r.report_id} · v{r.model_version || "?"}
                </option>
              ))}
          </select>
        </label>
      </div>

      <p className="muted" role="note">
        ⚠️ {meta.domain === "field" ? t("mp.fieldNote") : t("mp.labNote")}
      </p>

      <div className="stat-row">
        {[
          ["accuracy", "accuracy"],
          ["f1Macro", "f1_macro"],
          ["f1Weighted", "f1_weighted"],
          ["balancedAccuracy", "balanced_accuracy"],
        ].map(([label, field]) => (
          <div className="stat" key={field}>
            <span className="stat__value">{pct(report[field], 2)}</span>
            <span className="stat__label">
              {t(`mp.${label}`)}
              {other?.[field] != null && ` (${t("mp.vs")} ${pct(other[field], 2)})`}
            </span>
          </div>
        ))}
        <div className="stat">
          <span className="stat__value">{report.num_test_samples?.toLocaleString()}</span>
          <span className="stat__label">{t("mp.testImages")}</span>
        </div>
      </div>
      <p className="muted">
        {t("mp.meta", {
          model: `${meta.backbone || "?"} v${meta.model_version || "?"}`,
          dataset: meta.dataset_name || meta.report_id,
          split: meta.split || "test",
          date: meta.evaluated_at || "?",
        })}
        {meta.git_commit && ` · commit ${meta.git_commit}`}
      </p>

      {/* ---------------- class-wise table ---------------- */}
      <section className="acct-card" aria-label={t("mp.classTable")}>
        <h2>{t("mp.classTable")}</h2>
        <p className="muted">{t("mp.classTableHelp", { n: LOW_SUPPORT })}</p>
        <dl className="mp-defs">
          <dt>{t("mp.col.precision")}</dt>
          <dd>{t("mp.def.precision")}</dd>
          <dt>{t("mp.col.recall")}</dt>
          <dd>{t("mp.def.recall")}</dd>
          <dt>{t("mp.col.f1")}</dt>
          <dd>{t("mp.def.f1")}</dd>
          <dt>{t("mp.col.support")}</dt>
          <dd>{t("mp.def.support")}</dd>
        </dl>
        <div className="acct-form">
          <label>
            {t("mp.search")}
            <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} />
          </label>
          <label>
            {t("mp.cropFilter")}
            <select value={crop} onChange={(e) => setCrop(e.target.value)}>
              <option value="">{t("mp.allCrops")}</option>
              {crops(rows).map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="btn btn--ghost"
            onClick={() => download(`class-metrics-${reportId}.csv`, new Blob([rowsToCsv(sortRows(rows, "index"), meta)], { type: "text/csv" }))}
          >
            ⬇ {t("mp.exportCsv")}
          </button>
        </div>
        <div className="mp-scroll">
          <table className="table mp-table">
            <thead>
              <tr>
                {COLUMNS.map(([key, label]) => (
                  <th
                    key={key}
                    scope="col"
                    aria-sort={sort.key === key ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}
                  >
                    <button
                      type="button"
                      className="mp-sort"
                      title={t(`mp.def.${label}`, { defaultValue: "" })}
                      onClick={() => setSort((s) => ({ key, dir: s.key === key && s.dir === "asc" ? "desc" : "asc" }))}
                    >
                      {t(`mp.col.${label}`)} {sort.key === key ? (sort.dir === "asc" ? "▲" : "▼") : ""}
                    </button>
                  </th>
                ))}
                {deltas && <th scope="col">{t("mp.f1Delta")}</th>}
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.key} className={weak.has(r.key) ? "mp-weak" : undefined}>
                  <td>{r.crop}</td>
                  <td>
                    {r.disease}
                    {weak.has(r.key) && (
                      <>
                        {" "}
                        <span className="badge badge--low">{t("mp.weak")}</span>
                      </>
                    )}
                  </td>
                  {["precision", "recall", "f1"].map((k) => (
                    <td key={k} className="mono">
                      {pct(r[k])}
                      <Bar value={r[k]} />
                    </td>
                  ))}
                  <td className="mono">
                    {r.support}
                    {r.lowSupport && (
                      <span title={t("mp.lowSupport", { n: LOW_SUPPORT })} aria-label={t("mp.lowSupport", { n: LOW_SUPPORT })}>
                        {" "}
                        ⚠️
                      </span>
                    )}
                  </td>
                  <td className="mono">{r.tp}</td>
                  <td className="mono">{r.fp}</td>
                  <td className="mono">{r.fn}</td>
                  {deltas && (
                    <td className="mono">
                      {deltas.get(r.key)?.f1Delta == null
                        ? "—"
                        : `${deltas.get(r.key).f1Delta >= 0 ? "+" : ""}${(deltas.get(r.key).f1Delta * 100).toFixed(1)} pp`}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* ---------------- confusion matrix ---------------- */}
      <section className="acct-card" aria-label={t("mp.matrix")}>
        <h2>{t("mp.matrix")}</h2>
        <p className="muted">{t("mp.matrixHelp")}</p>
        <div className="acct-form">
          <label>
            {t("mp.show")}
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="count">{t("mp.counts")}</option>
              <option value="percent">{t("mp.percent")}</option>
            </select>
          </label>
          <label>
            {t("mp.zoom")}
            <select value={matrixCrop} onChange={(e) => setMatrixCrop(e.target.value)}>
              <option value="">{t("mp.allCrops")}</option>
              {crops(rows).map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
          <label className="mp-check">
            <input type="checkbox" checked={logScale} onChange={(e) => setLogScale(e.target.checked)} /> {t("mp.logScale")}
          </label>
          <button type="button" className="btn btn--ghost" onClick={() => download(`confusion-matrix-${reportId}.svg`, exportSvg())}>
            ⬇ SVG
          </button>
          <button type="button" className="btn btn--ghost" onClick={exportPng}>
            ⬇ PNG
          </button>
        </div>
        <div className="mp-scroll">
          <svg
            ref={svgRef}
            viewBox={`0 0 ${size} ${size}`}
            width={size}
            height={size}
            role="img"
            aria-label={t("mp.matrixAria", { n })}
            className="mp-matrix"
          >
            {matrix.idx.map((ri, i) => (
              <g key={ri}>
                <text x={labelW - 4} y={labelW + i * cellPx + cellPx * 0.7} textAnchor="end" style={{ fill: "var(--ink-dim)", fontSize: matrixCrop ? 11 : 8 }}>
                  {matrixCrop ? rows[ri].disease : ri + 1}
                </text>
                <text
                  transform={`translate(${labelW + i * cellPx + cellPx * 0.7}, ${labelW - 4}) rotate(-90)`}
                  style={{ fill: "var(--ink-dim)", fontSize: matrixCrop ? 11 : 8 }}
                >
                  {matrixCrop ? rows[ri].disease.slice(0, 22) : ri + 1}
                </text>
                {matrix.idx.map((ci, j) => {
                  const v = matrix.values[i][j];
                  const count = matrix.counts[i][j];
                  const diag = i === j;
                  const a = diag ? intensity(v, matrix.maxDiag) : intensity(v, matrix.maxOff, { log: logScale });
                  const tip = t("mp.cellTip", {
                    actual: labelOf(rows[ri]),
                    pred: labelOf(rows[ci]),
                    count,
                    share: pct(rowNormalize([matrix.counts[i]])[0][j]),
                  });
                  return (
                    <rect
                      key={ci}
                      x={labelW + j * cellPx}
                      y={labelW + i * cellPx}
                      width={cellPx - 1}
                      height={cellPx - 1}
                      rx={2}
                      tabIndex={count > 0 ? 0 : -1}
                      onClick={() => openCell(i, j)}
                      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && openCell(i, j)}
                      style={{
                        fill: diag ? "var(--confidence-high)" : count ? "var(--confidence-unreliable)" : "var(--bg-deep)",
                        fillOpacity: diag ? 0.25 + 0.75 * a : count ? 0.2 + 0.8 * a : 1,
                        cursor: count ? "pointer" : "default",
                      }}
                    >
                      <title>{tip}</title>
                    </rect>
                  );
                })}
              </g>
            ))}
          </svg>
        </div>
        {cell && (
          <div className="mp-cell" role="status">
            <strong>
              {t("mp.cellTip", {
                actual: labelOf(cell.a),
                pred: labelOf(cell.b),
                count: cell.count,
                share: pct(cell.a.support ? cell.count / cell.a.support : 0),
              })}
            </strong>
            {!report.metadata?.has_samples && cell.count > 0 && <p className="muted">{t("mp.noSamples")}</p>}
            {samples?.samples?.length > 0 && (
              <ul className="muted">
                {samples.samples.map((s) => (
                  <li key={s.sample_id}>
                    <span className="mono">{s.path || s.sample_id}</span>
                    {s.top3 && ` — ${s.top3.map(([c, p]) => `${c.split("___")[1] || c} ${pct(p, 0)}`).join(", ")}`}
                  </li>
                ))}
              </ul>
            )}
            {samples?.total > samples?.samples?.length && <p className="muted">{t("mp.moreSamples", { n: samples.total - samples.samples.length })}</p>}
          </div>
        )}
        <details>
          <summary>{t("mp.matrixTable")}</summary>
          <p className="muted">{t("mp.matrixTableHelp")}</p>
          <ol className="mp-legend">
            {matrix.idx.map((ri) => (
              <li key={ri} value={ri + 1}>
                {labelOf(rows[ri])}
              </li>
            ))}
          </ol>
          <div className="mp-scroll">
            <table className="table mono">
              <caption className="visually-hidden">{t("mp.matrix")}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("mp.actualPred")}</th>
                  {matrix.idx.map((ci) => (
                    <th key={ci} scope="col">
                      {ci + 1}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {matrix.idx.map((ri, i) => (
                  <tr key={ri}>
                    <th scope="row">{ri + 1}</th>
                    {matrix.values[i].map((v, j) => (
                      <td key={j}>{mode === "percent" ? pct(v, 0) : v}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      </section>

      <ReliabilityCard />
      <FieldPhotosCard classNames={report.class_names} />

      {/* ---------------- top confusions ---------------- */}
      <section className="acct-card" aria-label={t("mp.topConfusions")}>
        <h2>{t("mp.topConfusions")}</h2>
        <p className="muted">{t("mp.topConfusionsHelp")}</p>
        <table className="table">
          <thead>
            <tr>
              <th>{t("mp.actual")}</th>
              <th>{t("mp.predictedAs")}</th>
              <th>{t("mp.images")}</th>
              <th>{t("mp.questions")}</th>
            </tr>
          </thead>
          <tbody>
            {(report.top_confusions || []).map((c) => {
              const a = rows.find((r) => r.key === c.true);
              const b = rows.find((r) => r.key === c.pred);
              const q = (report.question_pairs || []).find(([x, y]) => (x === c.true && y === c.pred) || (x === c.pred && y === c.true));
              return (
                <tr key={`${c.true}->${c.pred}`}>
                  <td>{a ? labelOf(a) : c.true}</td>
                  <td>{b ? labelOf(b) : c.pred}</td>
                  <td className="mono">
                    {c.count} ({pct(c.share_of_true)})
                  </td>
                  <td>
                    {hasQuestionSet(report.question_pairs, c.true, c.pred) ? (
                      <span className={`badge ${q?.[2] ? "badge--low" : "badge--high"}`}>{q?.[2] ? t("mp.questionsDraft") : t("mp.questionsYes")}</span>
                    ) : (
                      <span className="muted">{t("mp.questionsNo")}</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>
    </main>
  );
}
