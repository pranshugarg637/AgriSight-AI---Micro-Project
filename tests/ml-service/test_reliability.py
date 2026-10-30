"""Conformal prediction, Look-Check and risk-coverage (mechanism tests; no real-data numbers)."""
import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.calibration.conformal import fit_conformal, prediction_set, evaluate_sets, _quantile
from app.calibration.risk_coverage import risk_coverage, rank_combine
from app.inference.confidence import ClassProbability, build_diagnosis
from app.inference.lookcheck import on_target_ratio, look_check, add_lesion_check, downgrade

NAMES = ["A", "B", "C"]


def test_conformal_quantile_and_coverage_guarantee():
    assert _quantile(np.array([0.1, 0.2, 0.3, 0.4]), 0.5) == 0.3  # ceil(5*0.5)=3rd smallest
    assert _quantile(np.array([0.1]), 0.05) == 1.0  # too few points -> include everything
    rng = np.random.default_rng(0)

    def sample(n):
        y = rng.integers(0, 3, n)
        logits = rng.normal(0, 1, (n, 3))
        logits[np.arange(n), y] += 1.5
        p = np.exp(logits) / np.exp(logits).sum(1, keepdims=True)
        return p, y

    p_cal, y_cal = sample(3000)
    p_test, y_test = sample(3000)
    cfg = fit_conformal(p_cal, y_cal, NAMES, alpha=0.1, class_conditional=True, min_per_class=30)
    ev = evaluate_sets(p_test, y_test, NAMES, cfg)
    assert ev["coverage"] >= 0.88  # 1 - alpha, up to sampling noise
    assert ev["min_class_coverage"] >= 0.86  # class-conditional: every class covered
    assert 1.0 <= ev["mean_set_size"] <= 3.0
    assert prediction_set(np.array([0.97, 0.02, 0.01]), NAMES, {"qhat": 0.1}) == ["A"]
    assert prediction_set(np.array([0.55, 0.40, 0.05]), NAMES, {"qhat": 0.7}) == ["A", "B"]


def test_small_classes_fall_back_to_marginal():
    p = np.array([[0.9, 0.05, 0.05]] * 50 + [[0.1, 0.8, 0.1]] * 5)
    y = np.array([0] * 50 + [1] * 5)
    cfg = fit_conformal(p, y, NAMES, alpha=0.1, min_per_class=30)
    assert "A" in cfg["class_qhat"] and "B" not in cfg["class_qhat"]
    assert {f["class"] for f in cfg["fallback_classes"]} == {"B", "C"}


def test_risk_coverage_prefers_a_score_that_ranks_errors_last():
    correct = np.array([True] * 8 + [False] * 2)
    good = np.array([0.9] * 8 + [0.1] * 2)
    bad = np.array([0.1] * 8 + [0.9] * 2)
    g, b = risk_coverage(good, correct), risk_coverage(bad, correct)
    assert g["aurc"] < b["aurc"]
    assert g["excess_aurc"] == pytest.approx(0.0)
    assert g["error_rate"] == 0.2 and g["curve"][-1]["coverage"] == 1.0
    assert rank_combine(np.array([1, 2, 3]), np.array([3, 2, 1])).tolist() == [0.5, 0.5, 0.5]


def _leaf_image():
    im = Image.new("RGB", (224, 224), (240, 240, 240))
    ImageDraw.Draw(im).ellipse((40, 40, 184, 184), fill=(60, 150, 50))
    return im


def test_look_check_measures_heat_on_leaf_and_only_acts_when_fitted():
    im = _leaf_image()
    on = np.zeros((224, 224)); on[100:120, 100:120] = 1.0  # centre of the leaf
    off = np.zeros((224, 224)); off[0:20, 0:20] = 1.0  # background corner
    a = look_check(on, im, None)
    b = look_check(off, im, None)
    assert a["on_leaf_ratio"] > 0.9 and b["on_leaf_ratio"] < 0.1
    assert a["fitted"] is False and b["downgraded"] is False  # not fitted -> measure only
    fitted = look_check(off, im, {"on_leaf_threshold": 0.4, "on_lesion_threshold": 0.2})
    assert fitted["downgraded"] and fitted["reason"] == "attention_off_leaf"
    assert on_target_ratio(np.zeros((4, 4)), np.ones((4, 4), bool)) is None
    lesion = np.zeros((224, 224), bool); lesion[150:170, 150:170] = True
    c = add_lesion_check(look_check(on, im, {"on_leaf_threshold": 0.4, "on_lesion_threshold": 0.2}), on, lesion)
    assert c["on_lesion_ratio"] == 0.0 and c["reason"] == "attention_off_lesion"


def test_downgrade_one_tier_never_up():
    d = build_diagnosis([ClassProbability("Tomato___Late_blight", 0.95), ClassProbability("Tomato___Early_blight", 0.05)])
    downgrade(d, "attention_off_leaf")
    assert d.confidence_level == "low" and not d.is_reliable and "not looking at the leaf" in d.message
    downgrade(d, "attention_off_leaf")
    assert d.confidence_level == "unreliable" and d.unreliable_reason == "attention_off_leaf"
    downgrade(d, "attention_off_leaf")
    assert d.confidence_level == "unreliable"


def test_inference_uses_fitted_conformal_and_look_check(monkeypatch, tmp_path):
    """The real InferenceService applies a fitted config (tiny untrained model, no dataset)."""
    import json, torch
    from app.config import get_settings
    from app.training.model_factory import build_model
    from app.inference.service import InferenceService, reset_inference_service_for_tests

    names = ["Tomato___Early_blight", "Tomato___Late_blight", "Tomato___healthy"]
    model = build_model("mobilenet_v2", num_classes=3, freeze_backbone=False, pretrained=False)
    torch.save(model.state_dict(), tmp_path / "m.pt")
    (tmp_path / "names.json").write_text(json.dumps(names))
    (tmp_path / "cfg.json").write_text(json.dumps({"backbone": "mobilenet_v2", "num_classes": 3, "image_size": 64, "model_version": "t",
                                                   "conformal": {"alpha": 0.05, "qhat": 0.99, "class_qhat": {}},
                                                   "look_check": {"on_leaf_threshold": 1.01}}))
    s = get_settings()
    monkeypatch.setattr(s, "MODEL_PATH", tmp_path / "m.pt")
    monkeypatch.setattr(s, "MODEL_CONFIG_PATH", tmp_path / "cfg.json")
    monkeypatch.setattr(s, "CLASS_NAMES_PATH", tmp_path / "names.json")
    reset_inference_service_for_tests()
    try:
        out = InferenceService.get_instance().predict(_leaf_image())
        assert set(out["conformal_set"]) == set(names)  # qhat 0.99 keeps every class with p >= 0.01
        assert out["conformal_coverage"] == pytest.approx(0.95)
        lc = out["look_check"]
        assert lc["fitted"] is True
        # threshold > 1 triggers whenever a ratio exists; an all-zero heat map gives no ratio and no judgement
        assert lc["downgraded"] == (lc["on_leaf_ratio"] is not None)
    finally:
        reset_inference_service_for_tests()
