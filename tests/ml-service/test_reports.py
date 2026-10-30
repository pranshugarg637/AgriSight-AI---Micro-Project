"""Model-performance reports: exact metrics from the confusion matrix, registry, API."""
import json
from pathlib import Path

import pytest

from app.evaluation import reports
from app.evaluation.reports import derive_from_confusion, enrich_report, readable_class

# Hand-computed example (also used in the frontend tests):
#            pred A  B  C
#   true A       45  3  2   (50)
#   true B        6 24  0   (30)
#   true C        0  0 20   (20)
CM = [[45, 3, 2], [6, 24, 0], [0, 0, 20]]
NAMES = ["Tomato___Early_blight", "Tomato___Late_blight", "Tomato___healthy"]


def test_hand_computed_metrics():
    d = derive_from_confusion(CM, NAMES)
    a, b, c = (d["per_class_metrics"][n] for n in NAMES)
    assert (a["tp"], a["fp"], a["fn"], a["support"]) == (45, 6, 5, 50)
    assert a["precision"] == pytest.approx(45 / 51)
    assert a["recall"] == pytest.approx(0.9)
    assert a["f1"] == pytest.approx(2 * (45 / 51) * 0.9 / ((45 / 51) + 0.9))
    assert b["precision"] == pytest.approx(24 / 27) and b["recall"] == pytest.approx(0.8)
    assert c["precision"] == pytest.approx(20 / 22) and c["recall"] == pytest.approx(1.0)
    assert d["accuracy"] == pytest.approx(0.89)
    # weighted recall always equals accuracy
    assert d["recall_weighted"] == pytest.approx(d["accuracy"])
    assert d["recall_macro"] == pytest.approx((0.9 + 0.8 + 1.0) / 3)
    assert d["balanced_accuracy"] == pytest.approx(d["recall_macro"])
    assert d["f1_macro"] == pytest.approx((a["f1"] + b["f1"] + c["f1"]) / 3)
    top = d["top_confusions"]
    assert (top[0]["true"], top[0]["pred"], top[0]["count"]) == ("Tomato___Late_blight", "Tomato___Early_blight", 6)
    assert top[0]["share_of_true"] == pytest.approx(0.2)
    assert readable_class("Corn_(maize)___Northern_Leaf_Blight") == ("Corn (maize)", "Northern Leaf Blight")


def test_bad_matrix_is_rejected():
    with pytest.raises(ValueError):
        derive_from_confusion([[1, 2]], NAMES)


def test_enrich_keeps_saved_values_and_adds_derived():
    saved = {"confusion_matrix": CM, "class_names": NAMES, "accuracy": 0.89,
             "per_class_metrics": {NAMES[0]: {"precision": 0.5, "recall": 0.9, "f1": 0.6, "support": 50}}}
    out = enrich_report(saved)
    assert out["per_class_metrics"][NAMES[0]]["precision"] == 0.5  # saved value wins
    assert out["per_class_metrics"][NAMES[0]]["tp"] == 45  # matrix-derived
    assert "f1_macro" in out and "top_confusions" in out


REAL = Path(__file__).resolve().parents[2] / "models" / "evaluation_report.json"


@pytest.mark.skipif(not REAL.exists(), reason="trained model report not present")
def test_derived_metrics_match_the_real_saved_report():
    """Recomputing from the real 38x38 matrix reproduces scikit-learn's saved numbers."""
    rep = json.loads(REAL.read_text())
    d = derive_from_confusion(rep["confusion_matrix"], rep["class_names"])
    assert d["accuracy"] == pytest.approx(rep["accuracy"])
    assert d["precision_weighted"] == pytest.approx(rep["precision_weighted"])
    assert d["f1_weighted"] == pytest.approx(rep["f1_weighted"])
    for name, m in rep["per_class_metrics"].items():
        assert d["per_class_metrics"][name]["precision"] == pytest.approx(m["precision"])
        assert d["per_class_metrics"][name]["recall"] == pytest.approx(m["recall"])
        assert d["per_class_metrics"][name]["support"] == m["support"]


def _settings_to(monkeypatch, tmp_path):
    from app.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "MODEL_PATH", tmp_path / "plant_disease_model.pt")
    monkeypatch.setattr(s, "MODEL_CONFIG_PATH", tmp_path / "model_config.json")
    (tmp_path / "model_config.json").write_text(json.dumps({"model_version": "9.9.9", "backbone": "mobilenet_v2"}))


def test_registry_lists_saves_and_serves_samples(monkeypatch, tmp_path):
    _settings_to(monkeypatch, tmp_path)
    assert reports.list_reports() == []
    base = {"confusion_matrix": CM, "class_names": NAMES, "accuracy": 0.89, "num_test_samples": 100, "per_class_metrics": {}}
    reports.save_report(base, reports.DEFAULT_REPORT_ID)
    preds = [{"sample_id": 0, "path": "Tomato___Late_blight/a.jpg", "true": NAMES[1], "pred": NAMES[0], "top3": [[NAMES[0], 0.6]]}]
    reports.save_report(base, "field-test", predictions=preds, metadata={"dataset_name": "Field", "domain": "field"})
    ids = [r["report_id"] for r in reports.list_reports()]
    assert ids == ["plantvillage-test", "field-test"]
    field = reports.load_report("field-test")
    assert field["metadata"]["domain"] == "field" and field["metadata"]["has_samples"] is True
    assert field["metadata"]["model_version"] == "9.9.9"
    assert reports.load_report("plantvillage-test")["metadata"]["has_samples"] is False
    s = reports.load_samples("field-test", NAMES[1], NAMES[0])
    assert s["total"] == 1 and s["samples"][0]["path"] == "Tomato___Late_blight/a.jpg"
    assert reports.load_report("../etc/passwd") is None
    with pytest.raises(ValueError):
        reports.save_report(base, "Bad Id!")


def test_research_api(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.config import get_settings

    _settings_to(monkeypatch, tmp_path)
    client = TestClient(app)
    headers = {"X-Internal-Token": get_settings().ML_INTERNAL_TOKEN}
    empty = client.get("/api/research/reports", headers=headers).json()
    assert empty["reports"] == [] and "run_evaluation" in empty["how_to_create"]
    assert client.get("/api/research/reports/plantvillage-test", headers=headers).status_code == 404
    reports.save_report({"confusion_matrix": CM, "class_names": NAMES, "accuracy": 0.89, "per_class_metrics": {}}, "plantvillage-test")
    body = client.get("/api/research/reports/plantvillage-test", headers=headers).json()
    assert body["per_class_metrics"][NAMES[1]]["fn"] == 6
    assert isinstance(body["question_pairs"], list)
    s = client.get(f"/api/research/reports/plantvillage-test/samples?true={NAMES[1]}&pred={NAMES[0]}", headers=headers).json()
    assert s["available"] is False and "--save-predictions" in s["how_to_create"]
