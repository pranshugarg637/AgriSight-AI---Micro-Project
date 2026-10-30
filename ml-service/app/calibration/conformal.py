"""
Split conformal prediction: instead of always one label, a short list of
diseases that contains the true one with a chosen probability (e.g. 95%).

Score: s(x, y) = 1 - p_y(x)  (calibrated softmax probability of class y).
Marginal:   qhat = the ceil((n+1)(1-alpha))/n quantile of the calibration scores
            -> P(true class in set) >= 1 - alpha on average.
Class-conditional (Mondrian): one qhat per class, from that class's own
            calibration examples -> the guarantee holds for EVERY class,
            including small ones such as Potato___healthy (152 images). Classes
            with fewer than `min_per_class` calibration examples fall back to
            the marginal qhat (and are listed in the report).

Assumption (state it in any report): calibration and future images are
exchangeable (drawn from the same distribution). Field photos are NOT
exchangeable with PlantVillage lab images, so the coverage guarantee only holds
for lab-like images until a field calibration set is collected.
"""
from __future__ import annotations

import math

import numpy as np


def _quantile(scores: np.ndarray, alpha: float) -> float:
    n = len(scores)
    if n == 0:
        return 1.0
    k = math.ceil((n + 1) * (1 - alpha))
    if k > n:
        return 1.0  # not enough data for this alpha: include everything
    return float(np.sort(scores)[k - 1])


def fit_conformal(probs: np.ndarray, labels: np.ndarray, class_names: list[str], alpha: float = 0.05,
                  class_conditional: bool = True, min_per_class: int = 30) -> dict:
    probs = np.asarray(probs, dtype=np.float64)
    labels = np.asarray(labels, dtype=np.int64)
    scores = 1.0 - probs[np.arange(len(labels)), labels]
    qhat = _quantile(scores, alpha)
    out = {"method": "split conformal, score 1 - p(y)", "alpha": alpha, "target_coverage": 1 - alpha,
           "n_calibration": int(len(labels)), "qhat": qhat, "class_conditional": class_conditional,
           "class_qhat": {}, "fallback_classes": []}
    if class_conditional:
        for k, name in enumerate(class_names):
            s_k = scores[labels == k]
            if len(s_k) >= min_per_class:
                out["class_qhat"][name] = _quantile(s_k, alpha)
            else:
                out["fallback_classes"].append({"class": name, "n": int(len(s_k))})
    return out


def prediction_set(probs: np.ndarray, class_names: list[str], cfg: dict) -> list[str]:
    """Classes whose score 1 - p is within their threshold, most likely first."""
    probs = np.asarray(probs, dtype=np.float64).ravel()
    q = cfg.get("qhat", 1.0)
    cq = cfg.get("class_qhat") or {}
    members = [(name, float(p)) for name, p in zip(class_names, probs) if 1.0 - p <= cq.get(name, q) + 1e-12]
    members.sort(key=lambda t: -t[1])
    return [m for m, _ in members]


def evaluate_sets(probs: np.ndarray, labels: np.ndarray, class_names: list[str], cfg: dict) -> dict:
    sizes, covered, per_class = [], [], {}
    for p, y in zip(np.asarray(probs), np.asarray(labels)):
        s = prediction_set(p, class_names, cfg)
        sizes.append(len(s))
        hit = class_names[int(y)] in s
        covered.append(hit)
        per_class.setdefault(class_names[int(y)], []).append(hit)
    sizes = np.array(sizes)
    class_cov = {k: float(np.mean(v)) for k, v in per_class.items()}
    return {
        "n": int(len(sizes)),
        "coverage": float(np.mean(covered)) if covered else None,
        "mean_set_size": float(sizes.mean()) if len(sizes) else None,
        "singleton_rate": float((sizes == 1).mean()) if len(sizes) else None,
        "empty_rate": float((sizes == 0).mean()) if len(sizes) else None,
        "set_size_histogram": {int(k): int(v) for k, v in zip(*np.unique(sizes, return_counts=True))} if len(sizes) else {},
        "min_class_coverage": min(class_cov.values()) if class_cov else None,
        "class_coverage": class_cov,
    }
