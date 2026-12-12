"""
Statistics for comparing segmentation models on the SAME test images.

  * bootstrap_ci       : percentile bootstrap CI for a mean (resampling images)
  * paired_comparison  : per-image differences B - A, mean difference with a
                         bootstrap CI (the effect size) and a Wilcoxon
                         signed-rank test

The Wilcoxon test uses scipy when it is installed; otherwise a normal
approximation with tie and zero corrections (Pratt is NOT used: zero
differences are dropped, as in scipy's default "wilcox" zero method).
"""
from __future__ import annotations

import math

import numpy as np


def bootstrap_ci(values, n_resamples: int = 2000, confidence: float = 0.95, seed: int = 0) -> dict:
    x = np.asarray(values, dtype=np.float64)
    if x.size == 0:
        return {"mean": None, "ci_low": None, "ci_high": None, "n": 0}
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, x.size, size=(n_resamples, x.size))
    means = x[idx].mean(axis=1)
    alpha = (1 - confidence) / 2
    return {
        "mean": float(x.mean()),
        "ci_low": float(np.quantile(means, alpha)),
        "ci_high": float(np.quantile(means, 1 - alpha)),
        "n": int(x.size),
        "confidence": confidence,
        "n_resamples": n_resamples,
    }


def _rank_with_ties(a: np.ndarray) -> np.ndarray:
    order = np.argsort(a, kind="mergesort")
    ranks = np.empty(a.size, dtype=np.float64)
    sorted_a = a[order]
    i = 0
    while i < a.size:
        j = i
        while j + 1 < a.size and sorted_a[j + 1] == sorted_a[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return ranks


def wilcoxon_signed_rank(diffs) -> dict:
    """Two-sided Wilcoxon signed-rank test on paired differences."""
    d = np.asarray(diffs, dtype=np.float64)
    d = d[d != 0]
    n = int(d.size)
    if n == 0:
        return {"statistic": None, "p_value": None, "n_nonzero": 0, "method": "no non-zero differences"}
    try:
        from scipy.stats import wilcoxon  # optional dependency

        res = wilcoxon(d, zero_method="wilcox", alternative="two-sided")
        return {"statistic": float(res.statistic), "p_value": float(res.pvalue), "n_nonzero": n,
                "method": "scipy.stats.wilcoxon"}
    except ImportError:
        pass
    ranks = _rank_with_ties(np.abs(d))
    w_plus = float(ranks[d > 0].sum())
    w_minus = float(ranks[d < 0].sum())
    t = min(w_plus, w_minus)
    mean = n * (n + 1) / 4.0
    _, counts = np.unique(np.abs(d), return_counts=True)
    var = n * (n + 1) * (2 * n + 1) / 24.0 - float(((counts ** 3) - counts).sum()) / 48.0
    if var <= 0:
        return {"statistic": t, "p_value": None, "n_nonzero": n, "method": "normal approximation (zero variance)"}
    z = (t - mean) / math.sqrt(var)
    p = math.erfc(abs(z) / math.sqrt(2.0))
    return {"statistic": t, "p_value": float(min(1.0, p)), "n_nonzero": n, "z": float(z),
            "method": "normal approximation with tie correction"}


def paired_comparison(scores_a, scores_b, names=None, n_resamples: int = 2000, seed: int = 0) -> dict:
    """Compares B against A on the same images: positive mean difference = B is better."""
    a = np.asarray(scores_a, dtype=np.float64)
    b = np.asarray(scores_b, dtype=np.float64)
    if a.shape != b.shape:
        raise ValueError(f"paired scores must have the same length, got {a.shape} and {b.shape}")
    diffs = b - a
    out = {
        "n_images": int(a.size),
        "mean_a": float(a.mean()) if a.size else None,
        "mean_b": float(b.mean()) if b.size else None,
        "mean_difference_b_minus_a": bootstrap_ci(diffs, n_resamples=n_resamples, seed=seed),
        "median_difference_b_minus_a": float(np.median(diffs)) if a.size else None,
        "n_b_better": int((diffs > 0).sum()),
        "n_a_better": int((diffs < 0).sum()),
        "n_tied": int((diffs == 0).sum()),
        "wilcoxon": wilcoxon_signed_rank(diffs),
    }
    if names is not None:
        out["per_image_difference"] = [{"name": n, "diff": float(x)} for n, x in zip(names, diffs)]
    return out
