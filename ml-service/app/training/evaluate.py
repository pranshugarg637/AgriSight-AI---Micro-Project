"""
Evaluation utilities shared by the training script and standalone evaluation runs.
Produces real, unmodified metrics -- nothing here inflates or fakes results.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
import torch
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    precision_recall_fscore_support,
)

logger = logging.getLogger(__name__)


def _sample_ids(dataset) -> list[str] | None:
    """Relative file paths for an ImageFolder or a Subset of one (for drill-down)."""
    try:
        base, idx = dataset, None
        while hasattr(base, "dataset") and hasattr(base, "indices"):
            idx = [base.indices[i] for i in idx] if idx is not None else list(base.indices)
            base = base.dataset
        samples = getattr(base, "samples", None)
        if samples is None:
            return None
        root = Path(getattr(base, "root", "."))
        order = idx if idx is not None else range(len(samples))
        out = []
        for i in order:
            p = Path(samples[i][0])
            try:
                out.append(str(p.relative_to(root)).replace("\\", "/"))
            except ValueError:
                out.append(p.name)
        return out
    except Exception:  # pragma: no cover - drill-down is optional
        return None


def evaluate_model(model, data_loader, class_names: list[str], device, return_predictions: bool = False) -> dict:
    model.eval()
    all_preds, all_labels, all_top3 = [], [], []

    with torch.no_grad():
        for images, labels in data_loader:
            images = images.to(device)
            outputs = model(images)
            preds = outputs.argmax(dim=1).cpu().numpy()
            all_preds.extend(preds.tolist())
            all_labels.extend(labels.numpy().tolist())
            if return_predictions:
                probs = torch.softmax(outputs, dim=1).cpu()
                top = torch.topk(probs, k=min(3, probs.shape[1]), dim=1)
                for vals, idxs in zip(top.values.tolist(), top.indices.tolist()):
                    all_top3.append([[class_names[i], round(float(v), 4)] for v, i in zip(vals, idxs)])

    if len(all_labels) == 0:
        raise ValueError("Evaluation dataset is empty; cannot compute metrics.")

    accuracy = accuracy_score(all_labels, all_preds)
    precision, recall, f1, support = precision_recall_fscore_support(
        all_labels, all_preds, average="weighted", zero_division=0
    )

    per_class_precision, per_class_recall, per_class_f1, per_class_support = precision_recall_fscore_support(
        all_labels, all_preds, average=None, zero_division=0, labels=list(range(len(class_names)))
    )

    cm = confusion_matrix(all_labels, all_preds, labels=list(range(len(class_names))))

    per_class_metrics = {}
    for idx, name in enumerate(class_names):
        per_class_metrics[name] = {
            "precision": float(per_class_precision[idx]),
            "recall": float(per_class_recall[idx]),
            "f1": float(per_class_f1[idx]),
            "support": int(per_class_support[idx]),
        }

    report = {
        "accuracy": float(accuracy),
        "precision_weighted": float(precision),
        "recall_weighted": float(recall),
        "f1_weighted": float(f1),
        "confusion_matrix": cm.tolist(),
        "class_names": class_names,
        "per_class_metrics": per_class_metrics,
        "num_test_samples": len(all_labels),
    }
    # Macro averages, balanced accuracy, per-class TP/FP/FN and top confusions,
    # all derived exactly from the confusion matrix (see app/evaluation/reports.py).
    from app.evaluation.reports import enrich_report

    report = enrich_report(report)
    if return_predictions:
        ids = _sample_ids(data_loader.dataset) or [str(i) for i in range(len(all_labels))]
        report["_predictions"] = [
            {"sample_id": i, "path": ids[i] if i < len(ids) else None, "true": class_names[t], "pred": class_names[p], "top3": all_top3[i]}
            for i, (t, p) in enumerate(zip(all_labels, all_preds))
        ]
    return report


def save_evaluation_report(report: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(report, f, indent=2)
    logger.info("Evaluation report saved to %s", path)
