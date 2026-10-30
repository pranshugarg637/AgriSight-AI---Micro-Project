/**
 * Pure helpers for the Model Performance page (kept separate so they are
 * unit-tested). All inputs come from a saved evaluation report; nothing here
 * invents or smooths numbers.
 */

/** Below this many test images a class's numbers are unreliable. */
export const LOW_SUPPORT = 30;

export function classRows(report) {
  const pc = report?.per_class_metrics || {};
  return (report?.class_names || Object.keys(pc)).map((key, index) => {
    const m = pc[key] || {};
    const [crop, disease] = m.crop ? [m.crop, m.disease] : splitClass(key);
    return {
      key,
      index,
      crop,
      disease,
      precision: m.precision ?? null,
      recall: m.recall ?? null,
      f1: m.f1 ?? null,
      support: m.support ?? null,
      tp: m.tp ?? null,
      fp: m.fp ?? null,
      fn: m.fn ?? null,
      lowSupport: m.support != null && m.support < LOW_SUPPORT,
    };
  });
}

export function splitClass(key) {
  const [crop, ...rest] = String(key).split("___");
  return [crop.replace(/_/g, " ").trim(), (rest.join("___") || key).replace(/_/g, " ").trim()];
}

export function crops(rows) {
  return [...new Set(rows.map((r) => r.crop))].sort((a, b) => a.localeCompare(b));
}

/** Keys of the `n` classes with the lowest F1 (ties broken by name). */
export function weakestKeys(rows, n = 5) {
  return new Set(
    [...rows]
      .filter((r) => r.f1 != null && r.support > 0)
      .sort((a, b) => a.f1 - b.f1 || a.key.localeCompare(b.key))
      .slice(0, n)
      .map((r) => r.key)
  );
}

export function filterRows(rows, { search = "", crop = "" } = {}) {
  const q = search.trim().toLowerCase();
  return rows.filter((r) => (!crop || r.crop === crop) && (!q || `${r.crop} ${r.disease}`.toLowerCase().includes(q)));
}

export function sortRows(rows, key = "f1", dir = "asc") {
  const k = dir === "desc" ? -1 : 1;
  return [...rows].sort((a, b) => {
    const va = a[key];
    const vb = b[key];
    if (va == null && vb == null) return 0;
    if (va == null) return 1;
    if (vb == null) return -1;
    if (typeof va === "string") return k * va.localeCompare(vb);
    return k * (va - vb) || a.key.localeCompare(b.key);
  });
}

/** Row-normalised matrix: each cell / row total (row-normalised diagonal = recall). */
export function rowNormalize(cm) {
  return cm.map((row) => {
    const total = row.reduce((a, b) => a + b, 0);
    return row.map((v) => (total ? v / total : 0));
  });
}

/** Sub-matrix for the given class indices (crop zoom). */
export function subMatrix(cm, indices) {
  return indices.map((i) => indices.map((j) => cm[i][j]));
}

/** Colour intensity in [0,1]; log scale keeps 1-2 image mistakes visible. */
export function intensity(value, max, { log = false } = {}) {
  if (!value || !max) return 0;
  if (log) return Math.log1p(value) / Math.log1p(max);
  return value / max;
}

/** Per-class differences between two reports with the same classes. */
export function compareRows(rowsA, rowsB) {
  const byKey = new Map(rowsB.map((r) => [r.key, r]));
  return rowsA.map((a) => {
    const b = byKey.get(a.key);
    return {
      key: a.key,
      f1Delta: b && a.f1 != null && b.f1 != null ? b.f1 - a.f1 : null,
      recallDelta: b && a.recall != null && b.recall != null ? b.recall - a.recall : null,
      precisionDelta: b && a.precision != null && b.precision != null ? b.precision - a.precision : null,
      inOther: Boolean(b),
    };
  });
}

const csvCell = (v) => {
  const s = v == null ? "" : String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

export function rowsToCsv(rows, meta = {}) {
  const header = ["class_key", "crop", "disease", "precision", "recall", "f1", "support", "tp", "fp", "fn"];
  const lines = [
    `# report=${meta.report_id || ""} model=${meta.model_version || ""} dataset=${meta.dataset_name || ""} split=${meta.split || ""} evaluated=${meta.evaluated_at || ""}`,
    header.join(","),
    ...rows.map((r) => [r.key, r.crop, r.disease, fmt4(r.precision), fmt4(r.recall), fmt4(r.f1), r.support, r.tp, r.fp, r.fn].map(csvCell).join(",")),
  ];
  return lines.join("\n") + "\n";
}

const fmt4 = (v) => (v == null ? "" : Number(v).toFixed(4));
export const pct = (v, d = 1) => (v == null ? "—" : `${(v * 100).toFixed(d)}%`);

/** Is there a symptom-question set for this pair of classes (either order)? */
export function hasQuestionSet(pairs = [], a, b) {
  return pairs.some(([x, y]) => (x === a && y === b) || (x === b && y === a));
}
