"""
Selective prediction: if the system only answers when a score is above a
threshold, how many answers does it give (coverage) and how many of those are
wrong (risk)? The area under the risk-coverage curve (AURC) summarises a
score: lower = the score is better at putting wrong answers at the bottom.

Used to compare softmax confidence, temperature scaling, the energy score,
Look-Check and combinations (app/calibration/fit_all.py).
"""
from __future__ import annotations

import numpy as np


def risk_coverage(score: np.ndarray, correct: np.ndarray, points: int = 20) -> dict:
    score = np.asarray(score, dtype=np.float64)
    correct = np.asarray(correct, dtype=bool)
    n = len(score)
    if n == 0:
        return {"aurc": None, "curve": []}
    order = np.argsort(-score, kind="mergesort")
    errors = (~correct[order]).astype(np.float64)
    cum_risk = np.cumsum(errors) / np.arange(1, n + 1)
    aurc = float(cum_risk.mean())
    # Optimal AURC for this error rate (excess AURC = aurc - optimal).
    k = int((~correct).sum())
    opt = np.concatenate([np.zeros(n - k), np.ones(k)])
    optimal = float((np.cumsum(opt) / np.arange(1, n + 1)).mean())
    curve = []
    for c in np.linspace(0.05, 1.0, points):
        m = max(1, int(round(c * n)))
        curve.append({"coverage": round(m / n, 4), "risk": float(cum_risk[m - 1])})
    return {"aurc": aurc, "optimal_aurc": optimal, "excess_aurc": aurc - optimal, "error_rate": k / n, "curve": curve}


def rank_combine(*scores: np.ndarray) -> np.ndarray:
    """Average of per-score ranks (scale-free combination of reliability signals)."""
    ranks = [np.argsort(np.argsort(np.asarray(s, dtype=np.float64))) / max(1, len(s) - 1) for s in scores]
    return np.mean(ranks, axis=0)
