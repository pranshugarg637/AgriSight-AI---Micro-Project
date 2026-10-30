"""
Weather-conditioned outbreak forecasting (RESEARCH). Status: BLOCKED until real
historical outbreak observations exist (app.research.requirements["outbreak"]).

Until then the app only shows the cited rule-based "risk indicator"
(backend/src/services/riskEngine.js), clearly labelled "environmental
suitability, not a prediction". This module holds the feature builder so the
experiment (rule baseline vs Random Forest vs gradient boosting vs LSTM, per
horizon 24 h / 48 h / 7 d, evaluated with AUROC / Brier / calibration) can start
as soon as data exists.
"""
from __future__ import annotations

import numpy as np


def weather_features(hourly: list[dict], hours: int = 168) -> np.ndarray:
    """Summary features of the last `hours` hours: mean/max temp, mean RH, hours RH>=90, total rain, rainy hours."""
    h = hourly[-hours:]
    t = np.array([x.get("temperature_c") or np.nan for x in h], float)
    rh = np.array([x.get("relative_humidity") or np.nan for x in h], float)
    rain = np.array([x.get("precipitation_mm") or 0.0 for x in h], float)
    return np.array([np.nanmean(t), np.nanmax(t), np.nanmean(rh), float((rh >= 90).sum()), rain.sum(), float((rain > 0).sum())])


if __name__ == "__main__":
    from app.research.requirements import require

    require("outbreak")
