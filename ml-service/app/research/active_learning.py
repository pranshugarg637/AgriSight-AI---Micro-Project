"""
Active learning: which unreviewed scans should an expert label next?

Strategies (compare against random sampling -- the research question is how
many expert labels are needed to reach a target accuracy):
  least_confidence  1 - max p
  margin            p1 - p2 (smaller = more informative)
  entropy           -sum p log p
  diversity         k-center greedy on embeddings (covers the feature space)
  random            baseline

Inputs are the probabilities (and optionally embeddings) the model produced for
real scans in the expert queue. Status: IMPLEMENTED; the label-efficiency
experiment is BLOCKED until enough expert-reviewed field scans exist.
"""
from __future__ import annotations

import numpy as np


def least_confidence(probs: np.ndarray) -> np.ndarray:
    return 1.0 - np.asarray(probs).max(axis=1)


def margin(probs: np.ndarray) -> np.ndarray:
    s = np.sort(np.asarray(probs), axis=1)
    return -(s[:, -1] - s[:, -2])  # higher = more informative


def entropy(probs: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(probs), 1e-12, 1.0)
    return -(p * np.log(p)).sum(axis=1)


def k_center_greedy(embeddings: np.ndarray, k: int, seed: int = 0) -> list[int]:
    x = np.asarray(embeddings, dtype=np.float64)
    n = len(x)
    if n == 0 or k <= 0:
        return []
    rng = np.random.default_rng(seed)
    chosen = [int(rng.integers(n))]
    dist = np.linalg.norm(x - x[chosen[0]], axis=1)
    while len(chosen) < min(k, n):
        i = int(dist.argmax())
        chosen.append(i)
        dist = np.minimum(dist, np.linalg.norm(x - x[i], axis=1))
    return chosen


def select(probs: np.ndarray, k: int, strategy: str = "entropy", embeddings: np.ndarray | None = None, seed: int = 0) -> list[int]:
    n = len(probs)
    k = min(k, n)
    if strategy == "random":
        return np.random.default_rng(seed).choice(n, size=k, replace=False).tolist()
    if strategy == "diversity":
        if embeddings is None:
            raise ValueError("diversity needs embeddings")
        return k_center_greedy(embeddings, k, seed)
    score = {"least_confidence": least_confidence, "margin": margin, "entropy": entropy}[strategy](probs)
    return np.argsort(-score, kind="mergesort")[:k].tolist()
