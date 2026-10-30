"""
Research dashboard data: saved model-performance reports (class-wise
precision / recall / F1 / support, confusion matrix, top confusions) and the
per-sample predictions behind a confusion-matrix cell.

Read-only. Reports are produced by real evaluation runs; see
app/evaluation/reports.py. A missing report is a 404 with the command that
creates it -- never placeholder numbers.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.evaluation import reports

router = APIRouter()

_HOW_TO = (
    "No evaluation report yet. Create one with: cd ml-service && python -m app.training.run_evaluation "
    "(or train the model: python -m app.training.train)."
)


@router.get("/research/reports")
async def list_reports():
    items = reports.list_reports()
    return {"reports": items, "default_report_id": reports.DEFAULT_REPORT_ID if items else None, "how_to_create": _HOW_TO}


@router.get("/research/reports/{report_id}")
async def get_report(report_id: str):
    report = reports.load_report(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail=_HOW_TO)
    return report


@router.get("/research/reports/{report_id}/samples")
async def get_samples(
    report_id: str,
    true: str = Query(..., min_length=1, max_length=160, alias="true"),
    pred: str = Query(..., min_length=1, max_length=160),
    limit: int = Query(default=50, ge=1, le=200),
):
    if reports.load_report(report_id) is None:
        raise HTTPException(status_code=404, detail=_HOW_TO)
    out = reports.load_samples(report_id, true, pred, limit=limit)
    if not out["available"]:
        out["how_to_create"] = (
            "Per-image predictions were not saved for this report. Re-run: "
            "cd ml-service && python -m app.training.run_evaluation --save-predictions"
        )
    return out


@router.get("/research/reliability")
async def get_reliability():
    """Conformal coverage, Look-Check and risk-coverage (AURC) from python -m app.calibration.fit_all."""
    import json

    from app.config import get_settings

    path = get_settings().MODEL_PATH.parent / "reports" / "reliability.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Not measured yet. Run: cd ml-service && python -m app.calibration.fit_all --max-samples 2000")
    return json.loads(path.read_text(encoding="utf-8"))
