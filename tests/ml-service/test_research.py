"""Research modules: architecture/maths tests only -- nothing here is trained or validated."""
import json

import numpy as np
import pytest
import torch
from PIL import Image

from app.research.fusion import AgriFusionR, FusionConfig, MODALITIES
from app.research.active_learning import select, entropy, margin, least_confidence, k_center_greedy
from app.research.dedup import dhash, hamming, near_duplicates, hash_folder
from app.research.requirements import status, require
from app.research.ensemble import ensemble_uncertainty
from app.research.plantdoc import prepare
from app.research.temporal import linear_trend_forecast, ProgressionGRU
from app.research.outbreak import weather_features


def _batch(b=4, mask=None):
    torch.manual_seed(0)
    return {
        "image": torch.randn(b, 32), "symptom": torch.randint(0, 3, (b, 4)), "weather": torch.randn(b, 7, 3),
        "crop": torch.stack([torch.randint(0, 3, (b,)), torch.randint(0, 2, (b,))], 1), "history": torch.randn(b, 3, 5),
        "mask": mask if mask is not None else torch.ones(b, len(MODALITIES), dtype=torch.bool),
    }


@pytest.mark.parametrize("fusion", ["concat", "attention", "gated"])
def test_fusion_shapes_and_weights(fusion):
    cfg = FusionConfig(num_classes=5, image_dim=32, n_symptoms=4, n_crops=3, n_stages=2, history_features=5, hidden=16, fusion=fusion)
    model = AgriFusionR(cfg).eval()
    logits, w = model(_batch())
    assert logits.shape == (4, 5) and w.shape == (4, len(MODALITIES))
    assert torch.allclose(w.sum(1), torch.ones(4))


def test_missing_modality_is_masked_not_zero():
    cfg = FusionConfig(num_classes=5, image_dim=32, n_symptoms=4, n_crops=3, n_stages=2, history_features=5, hidden=16, fusion="gated")
    model = AgriFusionR(cfg).eval()
    mask = torch.ones(4, len(MODALITIES), dtype=torch.bool)
    mask[:, 2] = False  # no weather
    b1, b2 = _batch(mask=mask), _batch(mask=mask)
    b2["weather"] = b2["weather"] * 100  # garbage in a masked modality must not change anything
    l1, w1 = model(b1)
    l2, _ = model(b2)
    assert torch.allclose(l1, l2)
    assert torch.all(w1[:, 2] == 0)


def test_active_learning_strategies():
    p = np.array([[0.98, 0.01, 0.01], [0.4, 0.35, 0.25], [0.6, 0.39, 0.01]])
    assert select(p, 1, "least_confidence") == [1]
    assert select(p, 1, "entropy") == [1]
    assert select(p, 1, "margin") == [1]
    assert len(set(select(p, 2, "random"))) == 2
    emb = np.array([[0, 0], [0.1, 0], [10, 10]])
    assert all(2 in k_center_greedy(emb, 2, seed=s) for s in range(5))  # the far point is always picked
    with pytest.raises(ValueError):
        select(p, 1, "diversity")


def test_dedup_finds_near_copies(tmp_path):
    rng = np.random.default_rng(0)
    a = (rng.random((64, 64, 3)) * 255).astype(np.uint8)
    Image.fromarray(a).save(tmp_path / "a.jpg")
    Image.fromarray(np.clip(a.astype(int) + 3, 0, 255).astype(np.uint8)).save(tmp_path / "a_copy.jpg")
    Image.fromarray((rng.random((64, 64, 3)) * 255).astype(np.uint8)).save(tmp_path / "b.jpg")
    pairs = near_duplicates(hash_folder(tmp_path))
    assert [(x, y) for x, y, _ in pairs] == [("a.jpg", "a_copy.jpg")]
    assert hamming(dhash(Image.open(tmp_path / "a.jpg")), dhash(Image.open(tmp_path / "b.jpg"))) > 4


def test_blocked_tasks_refuse_to_train_without_real_data():
    for task in ("multimodal", "progression", "outbreak", "multilabel"):
        s = status(task)
        assert s["status"] == "BLOCKED" and s["needs"]
        with pytest.raises(SystemExit) as e:
            require(task)
        assert "No" in str(e.value) and "invented" in str(e.value)


def test_small_helpers():
    u = ensemble_uncertainty(np.array([[0.9, 0.1], [0.1, 0.9]]))
    assert u["mutual_information"] > 0.3  # members disagree
    agree = ensemble_uncertainty(np.array([[0.9, 0.1], [0.9, 0.1]]))
    assert agree["mutual_information"] == pytest.approx(0.0, abs=1e-9)
    assert linear_trend_forecast(np.array([0, 7, 14]), np.array([5, 10, 15]), 7) == pytest.approx(20.0)
    assert ProgressionGRU()(torch.randn(2, 4, 3))[0].shape == (2,)
    f = weather_features([{"temperature_c": 20, "relative_humidity": 95, "precipitation_mm": 1}] * 24)
    assert f[3] == 24 and f[4] == 24


def test_plantdoc_prepare_maps_only_known_classes(tmp_path):
    src = tmp_path / "pd"
    for name in ("Tomato leaf late blight", "Some new class"):
        (src / name).mkdir(parents=True)
        Image.new("RGB", (8, 8)).save(src / name / "x.jpg")
    rep = prepare(src, tmp_path / "out", ["Tomato___Late_blight"])
    assert rep["copied"] == {"Tomato___Late_blight": 1}
    assert rep["unmapped_folders"] == ["Some new class"]
