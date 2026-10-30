"""
Model-performance reports for the Research dashboard.

Everything here is derived from files written by a real evaluation run
(`app.training.evaluate.evaluate_model`, via `python -m app.training.train`
or `python -m app.training.run_evaluation`). Nothing is computed from
predictions on page load and nothing is estimated:

* `enrich_report(report)` adds the metrics the dashboard needs that can be
  derived exactly from the saved confusion matrix -- macro precision/recall/F1,
  balanced accuracy, per-class TP/FP/FN, top confusions -- so the original
  `models/evaluation_report.json` (made before these fields existed) can be
  shown without re-running anything.
* `list_reports()` finds every saved report:
    - models/evaluation_report.json            -> id "plantvillage-test"
    - models/reports/<report_id>.json          -> extra reports (field test set,
                                                  PlantDoc subset, new model versions)
  A report may have a sibling `<id>.predictions.jsonl` (one line per test image)
  that powers "show me the misclassified images" for a confusion-matrix cell.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from app.config import get_settings

logger = logging.getLogger(__name__)

DEFAULT_REPORT_ID = "plantvillage-test"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,80}$")


def readable_class(raw: str) -> tuple[str, str]:
    """'Corn_(maize)___Northern_Leaf_Blight' -> ('Corn (maize)', 'Northern Leaf Blight')."""
    crop, _, disease = raw.partition("___")
    return crop.replace("_", " ").strip(), (disease or raw).replace("_", " ").strip()


def _safe_div(a: float, b: float) -> float:
    return float(a) / float(b) if b else 0.0


def derive_from_confusion(cm: list[list[int]], class_names: list[str], top_n: int = 10) -> dict:
    """Exact metrics from a confusion matrix (rows = actual, columns = predicted)."""
    m = np.asarray(cm, dtype=np.int64)
    if m.ndim != 2 or m.shape[0] != m.shape[1] or m.shape[0] != len(class_names):
        raise ValueError("confusion matrix must be square and match class_names")
    tp = np.diag(m)
    support = m.sum(axis=1)
    predicted = m.sum(axis=0)
    fn = support - tp
    fp = predicted - tp
    n = int(m.sum())
    precision = np.array([_safe_div(tp[i], predicted[i]) for i in range(len(tp))])
    recall = np.array([_safe_div(tp[i], support[i]) for i in range(len(tp))])
    f1 = np.array([_safe_div(2 * precision[i] * recall[i], precision[i] + recall[i]) for i in range(len(tp))])
    present = support > 0
    weights = support / max(n, 1)

    per_class = {}
    for i, name in enumerate(class_names):
        crop, disease = readable_class(name)
        per_class[name] = {
            "crop": crop,
            "disease": disease,
            "precision": float(precision[i]),
            "recall": float(recall[i]),
            "f1": float(f1[i]),
            "support": int(support[i]),
            "tp": int(tp[i]),
            "fp": int(fp[i]),
            "fn": int(fn[i]),
            "predicted_count": int(predicted[i]),
        }

    off = [
        (int(m[i, j]), class_names[i], class_names[j])
        for i in range(len(class_names))
        for j in range(len(class_names))
        if i != j and m[i, j] > 0
    ]
    off.sort(key=lambda t: (-t[0], t[1], t[2]))
    top = [
        {
            "true": t,
            "pred": p,
            "count": c,
            "share_of_true": _safe_div(c, int(support[class_names.index(t)])),
        }
        for c, t, p in off[:top_n]
    ]

    return {
        "num_test_samples": n,
        "accuracy": _safe_div(int(tp.sum()), n),
        "balanced_accuracy": float(recall[present].mean()) if present.any() else 0.0,
        "precision_macro": float(precision[present].mean()) if present.any() else 0.0,
        "recall_macro": float(recall[present].mean()) if present.any() else 0.0,
        "f1_macro": float(f1[present].mean()) if present.any() else 0.0,
        "precision_weighted": float((precision * weights).sum()),
        "recall_weighted": float((recall * weights).sum()),
        "f1_weighted": float((f1 * weights).sum()),
        "per_class_metrics": per_class,
        "top_confusions": top,
    }


def enrich_report(report: dict) -> dict:
    """Add derived fields to a saved report. Saved values win where both exist."""
    derived = derive_from_confusion(report["confusion_matrix"], report["class_names"])
    out = dict(report)
    for key in ("balanced_accuracy", "precision_macro", "recall_macro", "f1_macro", "top_confusions"):
        out.setdefault(key, derived[key])
    for key in ("accuracy", "precision_weighted", "recall_weighted", "f1_weighted", "num_test_samples"):
        out.setdefault(key, derived[key])
    merged = {}
    saved_pc = report.get("per_class_metrics") or {}
    for name, d in derived["per_class_metrics"].items():
        merged[name] = {**d, **saved_pc.get(name, {})}
        # tp/fp/fn always come from the matrix
        for k in ("tp", "fp", "fn", "predicted_count", "crop", "disease"):
            merged[name][k] = d[k]
    out["per_class_metrics"] = merged
    return out


def reports_dir() -> Path:
    return get_settings().MODEL_PATH.parent / "reports"


def _default_report_path() -> Path:
    return get_settings().MODEL_PATH.parent / "evaluation_report.json"


def _model_config() -> dict:
    p = get_settings().MODEL_CONFIG_PATH
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except Exception:
        return {}


def _report_paths() -> dict[str, Path]:
    paths: dict[str, Path] = {}
    if _default_report_path().exists():
        paths[DEFAULT_REPORT_ID] = _default_report_path()
    d = reports_dir()
    if d.exists():
        for f in sorted(d.glob("*.json")):
            rid = f.stem
            if _ID_RE.match(rid) and not rid.endswith(".predictions"):
                paths.setdefault(rid, f)
    return paths


def _metadata(report_id: str, path: Path, report: dict) -> dict:
    cfg = _model_config()
    meta = dict(report.get("metadata") or {})
    meta.setdefault("report_id", report_id)
    meta.setdefault("model_version", cfg.get("model_version"))
    meta.setdefault("backbone", cfg.get("backbone"))
    meta.setdefault("dataset_name", "PlantVillage" if report_id == DEFAULT_REPORT_ID else None)
    meta.setdefault("split", "test")
    meta.setdefault("domain", "lab" if report_id == DEFAULT_REPORT_ID else None)
    meta.setdefault(
        "evaluated_at",
        datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    )
    meta["num_test_samples"] = report.get("num_test_samples")
    meta["has_samples"] = predictions_path(report_id).exists()
    return meta


def predictions_path(report_id: str) -> Path:
    if report_id == DEFAULT_REPORT_ID:
        return get_settings().MODEL_PATH.parent / "test_predictions.jsonl"
    return reports_dir() / f"{report_id}.predictions.jsonl"


def list_reports() -> list[dict]:
    out = []
    for rid, path in _report_paths().items():
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            meta = _metadata(rid, path, report)
            meta["accuracy"] = report.get("accuracy")
            out.append(meta)
        except Exception as e:  # pragma: no cover - logged and skipped
            logger.warning("Skipping unreadable report %s: %s", path, e)
    return out


def question_pairs() -> list[list]:
    """Class pairs that have a symptom-question set: [class_a, class_b, is_placeholder]."""
    try:
        from app.symptoms.questions import questions_dir

        out = []
        for f in sorted(Path(questions_dir()).glob("*.json")):
            try:
                doc = json.loads(f.read_text(encoding="utf-8"))
                a, b = (doc.get("classes") or [None, None])[:2]
                if a and b:
                    out.append([a, b, bool(doc.get("source_is_placeholder"))])
            except Exception:
                continue
        return out
    except Exception:
        return []


def load_report(report_id: str) -> dict | None:
    if not _ID_RE.match(report_id or ""):
        return None
    path = _report_paths().get(report_id)
    if path is None:
        return None
    report = json.loads(path.read_text(encoding="utf-8"))
    enriched = enrich_report(report)
    enriched["metadata"] = _metadata(report_id, path, report)
    enriched["question_pairs"] = question_pairs()
    return enriched


def load_samples(report_id: str, true_class: str, pred_class: str, limit: int = 50) -> dict:
    """Misclassified (or correct, if true == pred) samples for one matrix cell."""
    path = predictions_path(report_id)
    if not path.exists():
        return {"available": False, "samples": [], "total": 0}
    samples, total = [], 0
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("true") == true_class and row.get("pred") == pred_class:
                total += 1
                if len(samples) < limit:
                    samples.append({k: row.get(k) for k in ("sample_id", "path", "true", "pred", "top3")})
    return {"available": True, "samples": samples, "total": total}


def save_report(report: dict, report_id: str, predictions: list[dict] | None = None, metadata: dict | None = None) -> Path:
    """Write a named report (+ optional per-sample predictions) for the dashboard."""
    if not _ID_RE.match(report_id):
        raise ValueError("report_id: lowercase letters, digits, '-', '_' or '.' only")
    if report_id == DEFAULT_REPORT_ID:
        path = _default_report_path()
    else:
        reports_dir().mkdir(parents=True, exist_ok=True)
        path = reports_dir() / f"{report_id}.json"
    body = dict(report)
    if metadata:
        body["metadata"] = {**(body.get("metadata") or {}), **metadata}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, indent=2), encoding="utf-8")
    if predictions is not None:
        with predictions_path(report_id).open("w", encoding="utf-8") as f:
            for row in predictions:
                f.write(json.dumps(row) + "\n")
    return path
