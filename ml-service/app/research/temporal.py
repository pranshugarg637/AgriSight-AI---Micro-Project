"""
Disease progression (RESEARCH). Status: IMPLEMENTED / BLOCKED (needs repeated
scans of the same plots -- app.research.requirements["progression"]).

Baselines and model: last-value, linear trend, and a small GRU over
(severity, days since last scan, treated?) sequences, all evaluated with
MAE / RMSE and prediction-interval coverage on held-out plots.
"""
from __future__ import annotations

import numpy as np
import torch
import torch.nn as nn


def linear_trend_forecast(days: np.ndarray, severity: np.ndarray, horizon_days: float) -> float:
    """Least-squares line through past points, clipped to 0-100 %."""
    days, severity = np.asarray(days, float), np.asarray(severity, float)
    if len(days) < 2:
        return float(severity[-1])
    a, b = np.polyfit(days, severity, 1)
    return float(np.clip(a * (days[-1] + horizon_days) + b, 0, 100))


class ProgressionGRU(nn.Module):
    """Predicts next severity (mean, log-variance) for an interval estimate."""

    def __init__(self, features: int = 3, hidden: int = 32):
        super().__init__()
        self.gru = nn.GRU(features, hidden, batch_first=True)
        self.out = nn.Linear(hidden, 2)

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        h = self.gru(x)[1][-1]
        mean, logvar = self.out(h).unbind(-1)
        return mean, logvar


if __name__ == "__main__":
    from app.research.requirements import require

    require("progression")
