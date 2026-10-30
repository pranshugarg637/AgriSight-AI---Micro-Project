"""What each blocked research task needs before it can be trained (shown by the scripts and the docs)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

REQUIREMENTS = {
    "multimodal": {
        "manifest": ROOT / "data" / "multimodal" / "manifest.jsonl",
        "min_records": 500,
        "needs": "Real cases with a leaf photo AND the farmer's symptom answers AND the weather of the past 7 days AND crop + growth stage, "
                 "each with a label verified by an expert. One JSON object per line: "
                 '{"image": "path.jpg", "label": "Tomato___Late_blight", "symptoms": {"q1": "yes"}, "weather": [[t, rh, rain], ...], '
                 '"crop": "Tomato", "stage": "flowering", "history": [...], "verified_by": "expert id"}',
    },
    "progression": {
        "manifest": ROOT / "data" / "progression" / "series.csv",
        "min_records": 50,
        "needs": "Repeated scans of the SAME plants/plots over time: plot_id, date, class_key, severity_percent (from the lesion model "
                 "or an expert), treatment, growth stage. At least 50 plots with 4+ scans each. Export from Account Mode with "
                 "`npm run export-series` once farmers have used plots/follow-ups.",
    },
    "outbreak": {
        "manifest": ROOT / "data" / "outbreak" / "observations.csv",
        "min_records": 300,
        "needs": "Historical disease observations (date, district, crop, disease present yes/no) from surveys or state agriculture "
                 "department records, to pair with past weather. Without real outbreak labels only the cited rule-based risk "
                 "indicator may be shown.",
    },
    "multilabel": {
        "manifest": ROOT / "data" / "multilabel" / "annotations.jsonl",
        "min_records": 300,
        "needs": "Leaf photos annotated by experts with EVERY condition present (several labels per image) and, ideally, lesion "
                 "polygons per condition. A single-label dataset such as PlantVillage cannot be used as multi-label ground truth.",
    },
}


def status(task: str) -> dict:
    r = REQUIREMENTS[task]
    path = Path(r["manifest"])
    n = 0
    if path.exists():
        n = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip()) - (1 if path.suffix == ".csv" else 0)
    ready = n >= r["min_records"]
    return {"task": task, "status": "READY" if ready else "BLOCKED", "records": max(n, 0), "min_records": r["min_records"],
            "manifest": str(path), "needs": r["needs"]}


def require(task: str) -> None:
    s = status(task)
    if s["status"] != "READY":
        raise SystemExit(
            f"BLOCKED: {task} cannot be trained yet ({s['records']} of {s['min_records']} real records in {s['manifest']}).\n"
            f"What is needed: {s['needs']}\nNothing was trained and no data was invented."
        )
