"""Split manifest + duplicate audit, statistics, healthy-leaf check, and a tiny ablation run."""
import json
import shutil

import numpy as np
import pytest
import torch
from PIL import Image

from app.segmentation.dataset import SegmentationDataset, SegmentationDatasetError, split_pairs, validate_segmentation_dataset
from app.segmentation.split_audit import (
    find_duplicate_groups, load_manifest, resolve_split, same_split, split_pairs_grouped,
)
from app.segmentation.stats import bootstrap_ci, paired_comparison, wilcoxon_signed_rank
from seg_fakes import write_dataset


def _pairs(base):
    return validate_segmentation_dataset(base, min_pairs=3)["pairs"]


def test_grouped_split_equals_old_split_when_no_duplicates(tmp_path):
    pairs = _pairs(write_dataset(tmp_path / "seg", n=20, size=48))
    old = split_pairs(pairs, 0.1, 0.1, seed=42)
    new = split_pairs_grouped(pairs, 0.1, 0.1, seed=42)
    assert [[p.name for p in part] for part in old] == [[p.name for p in part] for part in new]


def test_duplicates_are_found_and_never_cross_splits(tmp_path):
    base = write_dataset(tmp_path / "seg", n=20, size=48)
    # exact copy and a re-compressed near-copy of leaf_000
    shutil.copy(base / "images" / "leaf_000.jpg", base / "images" / "copy_exact.jpg")
    shutil.copy(base / "masks" / "leaf_000.png", base / "masks" / "copy_exact.png")
    Image.open(base / "images" / "leaf_000.jpg").save(base / "images" / "copy_near.jpg", quality=70)
    shutil.copy(base / "masks" / "leaf_000.png", base / "masks" / "copy_near.png")
    pairs = _pairs(base)

    groups, audit = find_duplicate_groups(pairs)
    group = next(g for g in groups if "leaf_000" in g)
    assert set(group) == {"leaf_000", "copy_exact", "copy_near"}
    assert audit["n_exact_duplicate_links"] == 1 and audit["n_near_duplicate_links"] >= 1
    assert sum(len(g) for g in groups) == len(pairs)

    for seed in range(10):
        train, val, test = split_pairs_grouped(pairs, 0.1, 0.1, seed=seed, groups=groups)
        homes = {name for name in group for part, label in ((train, "t"), (val, "v"), (test, "x"))
                 if name in {p.name for p in part}}
        assert homes == set(group)
        where = [label for part, label in ((train, "t"), (val, "v"), (test, "x"))
                 if any(p.name in group for p in part)]
        assert len(where) == 1, f"seed {seed}: duplicate group split across {where}"


def test_manifest_is_reused_and_a_different_split_is_refused(tmp_path):
    base = write_dataset(tmp_path / "seg", n=20, size=48)
    pairs = _pairs(base)
    mpath = tmp_path / "models" / "seg_split_manifest.json"
    kw = dict(dataset_path=base, val_split=0.1, test_split=0.1, manifest_path=mpath)
    tr1, va1, te1, m1 = resolve_split(pairs, seed=42, **kw)
    tr2, va2, te2, m2 = resolve_split(pairs, seed=42, **kw)
    assert same_split(m1, m2) and [p.name for p in te1] == [p.name for p in te2]
    assert load_manifest(mpath)["sizes"] == {"train": 16, "val": 2, "test": 2}
    assert (mpath.parent / "seg_dataset_audit.json").exists()
    with pytest.raises(SegmentationDatasetError):
        resolve_split(pairs, seed=7, **kw)
    _, _, _, m3 = resolve_split(pairs, seed=7, overwrite_split=True, **kw)
    assert m3["seed"] == 7 and load_manifest(mpath)["seed"] == 7


def test_augmentation_only_in_training(tmp_path):
    pairs = _pairs(write_dataset(tmp_path / "seg", n=4, size=48))
    ds = SegmentationDataset(pairs, 32, train=False)
    a, b = ds[0], ds[0]
    assert torch.equal(a[0], b[0]) and torch.equal(a[1], b[1])
    torch.manual_seed(0)
    train_ds = SegmentationDataset(pairs, 32, train=True)
    outs = [train_ds[0][0] for _ in range(5)]
    assert any(not torch.equal(outs[0], o) for o in outs[1:])


# --- statistics ----------------------------------------------------------------------

def test_bootstrap_ci_contains_mean_and_is_reproducible():
    vals = np.linspace(0.5, 0.9, 50)
    ci = bootstrap_ci(vals, n_resamples=500, seed=1)
    assert ci["ci_low"] <= ci["mean"] <= ci["ci_high"]
    assert ci == bootstrap_ci(vals, n_resamples=500, seed=1)
    assert bootstrap_ci([])["mean"] is None


def test_paired_comparison_direction_and_wilcoxon():
    rng = np.random.default_rng(0)
    a = rng.uniform(0.6, 0.8, 40)
    b = a + 0.05 + rng.normal(0, 0.01, 40)
    res = paired_comparison(a, b, n_resamples=500)
    assert res["mean_difference_b_minus_a"]["mean"] == pytest.approx(0.05, abs=0.01)
    assert res["mean_difference_b_minus_a"]["ci_low"] > 0
    assert res["n_b_better"] == 40
    assert res["wilcoxon"]["p_value"] < 0.001
    assert wilcoxon_signed_rank(np.zeros(5))["p_value"] is None
    with pytest.raises(ValueError):
        paired_comparison([1, 2], [1, 2, 3])


def test_wilcoxon_fallback_matches_scipy_when_available():
    scipy_stats = pytest.importorskip("scipy.stats")
    import app.segmentation.stats as st

    d = np.array([0.1, -0.05, 0.2, 0.3, -0.1, 0.15, 0.25, 0.05, -0.02, 0.4, 0.12, 0.33])
    ref = scipy_stats.wilcoxon(d, method="approx", correction=False)
    real_import = __builtins__["__import__"] if isinstance(__builtins__, dict) else __builtins__.__import__

    def no_scipy(name, *args, **kwargs):
        if name.startswith("scipy"):
            raise ImportError
        return real_import(name, *args, **kwargs)

    import builtins
    old = builtins.__import__
    builtins.__import__ = no_scipy
    try:
        res = st.wilcoxon_signed_rank(d)
    finally:
        builtins.__import__ = old
    assert res["method"].startswith("normal approximation")
    assert res["statistic"] == pytest.approx(float(ref.statistic))
    assert res["p_value"] == pytest.approx(float(ref.pvalue), rel=1e-6)


# --- healthy-leaf false-alarm check --------------------------------------------------------

def test_healthy_leaf_check_reports_false_alarms(tmp_path):
    from app.segmentation.evaluate import evaluate_healthy, list_healthy_images
    from seg_fakes import make_pair

    d = tmp_path / "healthy" / "Tomato___healthy"
    d.mkdir(parents=True)
    for i in range(5):
        Image.fromarray(make_pair(64, box=(0, 0, 0, 0), seed=i)[0]).save(d / f"h{i}.jpg")

    class AllLesion(torch.nn.Module):
        def forward(self, x):
            return torch.full((x.shape[0], 1, x.shape[2], x.shape[3]), 5.0)

    class NoLesion(torch.nn.Module):
        def forward(self, x):
            return torch.full((x.shape[0], 1, x.shape[2], x.shape[3]), -5.0)

    paths = list_healthy_images(tmp_path / "healthy")
    assert len(paths) == 5
    bad = evaluate_healthy(AllLesion(), paths, torch.device("cpu"), 32, 0.5, batch_size=2)
    good = evaluate_healthy(NoLesion(), paths, torch.device("cpu"), 32, 0.5, batch_size=2)
    assert bad["fraction_with_any_predicted_lesion"] == 1.0
    assert bad["mean_predicted_lesion_area_percent"] == pytest.approx(100.0)
    assert bad["severity_band_counts"].get("severe") == 5
    assert good["fraction_with_any_predicted_lesion"] == 0.0
    assert good["mean_predicted_lesion_area_percent"] == 0.0
    assert len(list_healthy_images(tmp_path / "healthy", max_images=3)) == 3
    # diseased class folders next to the healthy one are ignored
    sick = tmp_path / "healthy" / "Tomato___Late_blight"
    sick.mkdir()
    Image.fromarray(make_pair(64, seed=9)[0]).save(sick / "s0.jpg")
    assert len(list_healthy_images(tmp_path / "healthy")) == 5
    assert len(list_healthy_images(tmp_path / "healthy", folder_pattern="*")) == 6


# --- tiny end-to-end ablation (2 variants, 2 seeds, 1 epoch each) ---------------------------

@pytest.mark.slow
def test_tiny_ablation_end_to_end(tmp_path, monkeypatch):
    import sys

    from app.config import get_settings
    from app.segmentation import run_ablation

    base = write_dataset(tmp_path / "seg", n=20, size=48)
    s = get_settings()
    manifest = s.SEG_MODEL_PATH.parent / "seg_split_manifest.json"
    manifest.unlink(missing_ok=True)
    prefix = tmp_path / "results" / "ablation"
    monkeypatch.setattr(sys, "argv", [
        "run_ablation", "--dataset-path", str(base), "--variants", "A,E", "--seeds", "1,2",
        "--epochs", "1", "--fine-tune-epochs", "1", "--image-size", "32", "--batch-size", "4",
        "--patience", "1", "--no-pretrained", "--encoder", "resnet18", "--bootstrap", "200",
        "--output-root", str(tmp_path / "runs"), "--results-path", str(prefix)])
    try:
        run_ablation.main()
        res = json.loads(prefix.with_suffix(".json").read_text())
        assert set(res["variants"]) == {"A", "E"}
        for v in res["variants"].values():
            assert v["test"]["mean_dice"]["n"] == 2
            assert 0.0 <= v["test"]["mean_dice"]["mean"] <= 1.0
            assert v["n_parameters"] > 0
            assert v["cpu_seconds_per_image"]["mean"] > 0
        conf = [c for c in res["comparisons"] if c["kind"] == "confirmatory"]
        assert len(conf) == 1 and (conf[0]["a"], conf[0]["b"]) == ("A", "E")
        assert prefix.with_suffix(".csv").exists()
        assert "| E |" in prefix.with_suffix(".md").read_text()
        # resumable: a second call loads the finished runs instead of retraining
        mtime = (tmp_path / "runs" / "E" / "seed_1" / "lesion_seg_model.pt").stat().st_mtime
        run_ablation.main()
        assert (tmp_path / "runs" / "E" / "seed_1" / "lesion_seg_model.pt").stat().st_mtime == mtime
    finally:
        manifest.unlink(missing_ok=True)
        (manifest.parent / "seg_dataset_audit.json").unlink(missing_ok=True)


def test_training_into_serving_paths_backs_up_the_previous_model(tmp_path):
    from app.segmentation.train import backup_existing_run, output_paths

    paths = output_paths(tmp_path / "models")
    paths["dir"].mkdir(parents=True)
    assert backup_existing_run(paths) is None
    paths["model"].write_bytes(b"old-weights")
    paths["config"].write_text("{}")
    backup = backup_existing_run(paths)
    assert (backup / "lesion_seg_model.pt").read_bytes() == b"old-weights"
    assert (backup / "lesion_seg_config.json").exists()
