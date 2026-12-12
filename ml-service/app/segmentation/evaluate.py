"""
Held-out test evaluation for the lesion-segmentation model.

Usage (after `python -m app.segmentation.train`):
    python -m app.segmentation.evaluate
    python -m app.segmentation.evaluate --dataset-path D:/data/segmentation

    python -m app.segmentation.evaluate --healthy-dir D:/data/plantvillage_healthy

Writes models/seg_evaluation_report.json with mean + micro Dice and IoU,
pixel precision/recall, boundary F1, the Dice distribution, Dice by lesion
size, the worst images and per-image Dice (for paired statistics). Every
number comes from running the model on the test split -- nothing is typed in
by hand.

--healthy-dir adds a false-alarm check on leaves WITHOUT lesions (ground truth
= empty mask): how often the model paints any lesion, how much, and which
severity band the app would show. Healthy images are only evaluated, never
used for training or for choosing the threshold.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import logging
import time
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from torch.utils.data import DataLoader

from app.config import get_settings
from app.segmentation.dataset import SegmentationDataset, split_pairs, validate_segmentation_dataset
from app.segmentation.metrics import SegmentationMetricAccumulator
from app.segmentation.model import arch_from_config, build_seg_model_from_config

logger = logging.getLogger(__name__)


@torch.no_grad()
def evaluate_segmentation(model, loader, device, threshold: float, names: list[str] | None = None,
                          compute_boundary: bool = True, boundary_tolerance: int = 2,
                          criterion=None, keep_per_image: bool = False) -> tuple[dict, float | None]:
    """
    Runs the model over `loader` (must NOT be shuffled if `names` is given)
    and returns (summary_dict, mean_loss_or_None).
    """
    model.eval()
    acc = SegmentationMetricAccumulator(boundary_tolerance=boundary_tolerance, compute_boundary=compute_boundary)
    total_loss, total_n, i = 0.0, 0, 0
    for images, masks in loader:
        images, masks = images.to(device), masks.to(device)
        logits = model(images)
        if criterion is not None:
            total_loss += float(criterion(logits, masks).item()) * images.size(0)
            total_n += images.size(0)
        preds = (torch.sigmoid(logits) >= threshold).cpu().numpy()[:, 0]
        trues = (masks >= 0.5).cpu().numpy()[:, 0]
        for p, t in zip(preds, trues):
            acc.add(p, t, name=names[i] if names else None)
            i += 1
    summary = acc.summary()
    if keep_per_image:
        summary["per_image"] = [
            {k: r[k] for k in ("name", "dice", "iou", "true_lesion_fraction", "size_bucket", "boundary_f1") if k in r}
            for r in acc.per_image
        ]
    return summary, (total_loss / total_n if total_n else None)


def save_seg_report(report: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(report, f, indent=2)


def seg_report_path(settings=None) -> Path:
    settings = settings or get_settings()
    return settings.SEG_MODEL_PATH.parent / "seg_evaluation_report.json"


def seg_training_metrics_path(settings=None) -> Path:
    settings = settings or get_settings()
    return settings.SEG_MODEL_PATH.parent / "seg_training_metrics.json"


def build_test_report(model, test_pairs, seg_config: dict, device, threshold: float,
                      batch_size: int = 8, num_workers: int = 0) -> dict:
    if not test_pairs:
        raise ValueError("The test split is empty; cannot evaluate. Add more image/mask pairs.")
    loader = DataLoader(SegmentationDataset(test_pairs, seg_config["image_size"], train=False),
                        batch_size=batch_size, shuffle=False, num_workers=num_workers)
    summary, _ = evaluate_segmentation(model, loader, device, threshold, names=[p.name for p in test_pairs],
                                       keep_per_image=True)
    per_image = summary.pop("per_image")
    return {
        "task": "lesion_segmentation",
        "split": "test",
        "architecture_variant": arch_from_config(seg_config),
        "encoder": seg_config.get("encoder"),
        "n_parameters": seg_config.get("n_parameters"),
        "dataset_name": seg_config.get("dataset_name"),
        "n_test_images": len(test_pairs),
        "threshold": threshold,
        "evaluated_at_resolution": f"{seg_config['image_size']}x{seg_config['image_size']}",
        "model_version": seg_config.get("model_version"),
        "evaluated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "metrics": summary,
        "per_image": per_image,
        "notes": [
            "mean_* = average over images (each image counts equally).",
            "micro_* = pixels summed over the whole test set (large lesions weigh more).",
            "Empty-mask rule: both empty -> 1.0, exactly one empty -> 0.0.",
        ],
    }


HEALTHY_REPORT_NAME = "seg_healthy_report.json"
_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}


def list_healthy_images(healthy_dir: Path, max_images: int | None = None, seed: int = 0,
                        folder_pattern: str = "*healthy*") -> list[Path]:
    """
    Images under `healthy_dir` (recursive) whose folder path matches `folder_pattern`
    (case-insensitive), so pointing it at the whole PlantVillage folder only picks the
    *___healthy classes. Use folder_pattern="*" to take every image. A deterministic
    random subset if max_images is set.
    """
    root = Path(healthy_dir)
    pattern = folder_pattern.lower()

    def wanted(p: Path) -> bool:
        if pattern in ("", "*"):
            return True
        parts = list(p.relative_to(root).parts[:-1]) or [root.name]  # files directly in root: use root's name
        return any(fnmatch.fnmatch(part.lower(), pattern) for part in parts)

    files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in _IMAGE_EXTENSIONS and wanted(p))
    if not files:
        raise SystemExit(f"No .jpg/.png images in folders matching {folder_pattern!r} under {healthy_dir}")
    if max_images and len(files) > max_images:
        rng = np.random.default_rng(seed)
        files = sorted(files[i] for i in rng.choice(len(files), size=max_images, replace=False))
    return files


@torch.no_grad()
def evaluate_healthy(model, image_paths: list[Path], device, image_size: int, threshold: float,
                     batch_size: int = 8, settings=None) -> dict:
    """
    False-alarm check on healthy leaves. Ground truth is an empty mask, so any
    painted pixel is a false positive. Also reports the severity band the app
    would show, using the same leaf estimate and cut-offs as inference.py.
    """
    from app.segmentation.inference import compute_severity, estimate_leaf_mask, severity_band
    from app.training.dataset import IMAGENET_MEAN, IMAGENET_STD
    from torchvision.transforms import functional as TF

    settings = settings or get_settings()
    model.eval()
    rows = []
    for start in range(0, len(image_paths), batch_size):
        batch_paths = image_paths[start:start + batch_size]
        rgbs, xs = [], []
        for p in batch_paths:
            with Image.open(p) as im:
                rgb = im.convert("RGB").resize((image_size, image_size), Image.BILINEAR)
            rgbs.append(np.array(rgb))
            xs.append(TF.normalize(TF.to_tensor(rgb), IMAGENET_MEAN, IMAGENET_STD))
        probs = torch.sigmoid(model(torch.stack(xs).to(device)))[:, 0].cpu().numpy()
        for p, rgb, prob in zip(batch_paths, rgbs, probs):
            lesion = prob >= threshold
            pct = compute_severity(lesion, estimate_leaf_mask(rgb), settings.SEG_MIN_LEAF_FRACTION)
            rows.append({
                "name": str(p.name),
                "predicted_lesion_fraction": float(lesion.mean()),
                "severity_percent": pct,
                "severity_band": severity_band(pct, settings.SEG_SEVERITY_MILD_MAX, settings.SEG_SEVERITY_MODERATE_MAX),
            })
    n = len(rows)
    fractions = np.array([r["predicted_lesion_fraction"] for r in rows])
    bands: dict[str, int] = {}
    for r in rows:
        key = r["severity_band"] or "not_estimated"
        bands[key] = bands.get(key, 0) + 1
    any_lesion = int((fractions > 0).sum())
    return {
        "n_healthy_images": n,
        "fraction_with_any_predicted_lesion": any_lesion / n if n else None,
        "n_with_any_predicted_lesion": any_lesion,
        "mean_predicted_lesion_area_percent": float(100 * fractions.mean()) if n else None,
        "median_predicted_lesion_area_percent": float(100 * np.median(fractions)) if n else None,
        "p95_predicted_lesion_area_percent": float(100 * np.percentile(fractions, 95)) if n else None,
        "severity_band_counts": bands,
        "threshold": threshold,
        "note": "Healthy leaves have no lesions, so every painted pixel is a false alarm. Not used for training "
                "or threshold choice.",
        "worst_images": sorted(rows, key=lambda r: -r["predicted_lesion_fraction"])[:10],
    }


def load_trained_model(model_path: Path, config_path: Path, device):
    for p in (model_path, config_path):
        if not Path(p).exists():
            raise SystemExit(f"Missing {p}. Train first: python -m app.segmentation.train")
    with open(config_path) as f:
        seg_config = json.load(f)
    model = build_seg_model_from_config(seg_config)
    model.load_state_dict(torch.load(model_path, map_location=device))
    model.to(device).eval()
    return model, seg_config


def test_pairs_for_config(dataset_path: Path, seg_config: dict, min_pairs: int = 3):
    """Uses the saved split manifest when there is one; otherwise rebuilds the old seeded split."""
    from app.segmentation.split_audit import load_manifest, pairs_from_manifest

    report = validate_segmentation_dataset(Path(dataset_path), min_pairs=min_pairs)
    manifest_path = seg_config.get("split_manifest")
    manifest = load_manifest(Path(manifest_path)) if manifest_path else None
    if manifest is not None:
        return pairs_from_manifest(report["pairs"], manifest)
    return split_pairs(report["pairs"], seg_config["val_split"], seg_config["test_split"], seg_config.get("seed", 42))


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Evaluate the lesion-segmentation model on the test split.")
    parser.add_argument("--dataset-path", type=str, default=str(settings.SEG_DATASET_PATH))
    parser.add_argument("--threshold", type=float, default=None)
    parser.add_argument("--batch-size", type=int, default=settings.SEG_BATCH_SIZE)
    parser.add_argument("--model-dir", type=str, default=None,
                        help="folder with lesion_seg_model.pt + lesion_seg_config.json (default: serving paths)")
    parser.add_argument("--healthy-dir", type=str, default=None,
                        help="folder of healthy leaf photos (e.g. PlantVillage *___healthy) for the false-alarm check")
    parser.add_argument("--healthy-pattern", type=str, default="*healthy*",
                        help="only folders matching this name are used (default *healthy*; '*' = all images)")
    parser.add_argument("--max-healthy", type=int, default=1000, help="random subset size (fixed seed); 0 = all")
    parser.add_argument("--skip-test", action="store_true", help="only run the healthy-leaf check")
    args = parser.parse_args()

    if args.model_dir:
        model_dir = Path(args.model_dir)
        model_path, config_path = model_dir / "lesion_seg_model.pt", model_dir / "lesion_seg_config.json"
    else:
        model_dir, model_path, config_path = settings.SEG_MODEL_PATH.parent, settings.SEG_MODEL_PATH, settings.SEG_CONFIG_PATH
    report_path = model_dir / "seg_evaluation_report.json"

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model, seg_config = load_trained_model(model_path, config_path, device)
    threshold = args.threshold if args.threshold is not None else seg_config.get("threshold", settings.SEG_THRESHOLD)

    if not args.skip_test:
        _, _, test_pairs = test_pairs_for_config(Path(args.dataset_path), seg_config)
        test_report = build_test_report(model, test_pairs, seg_config, device, threshold, batch_size=args.batch_size)
        save_seg_report(test_report, report_path)
        m = test_report["metrics"]
        logger.info("Test Dice (mean/micro): %.4f / %.4f   IoU (mean/micro): %.4f / %.4f   n=%d",
                    m["mean_dice"], m["micro_dice"], m["mean_iou"], m["micro_iou"], m["n_images"])
        logger.info("Report written to %s", report_path)

    if args.healthy_dir:
        paths = list_healthy_images(Path(args.healthy_dir), args.max_healthy or None,
                                    folder_pattern=args.healthy_pattern)
        healthy = evaluate_healthy(model, paths, device, int(seg_config["image_size"]), threshold,
                                   batch_size=args.batch_size, settings=settings)
        healthy["healthy_dir"] = str(args.healthy_dir)
        healthy["architecture_variant"] = arch_from_config(seg_config)
        save_seg_report(healthy, model_dir / HEALTHY_REPORT_NAME)
        # Also attach a short summary to the main report so the metrics card can show it.
        if report_path.exists():
            with open(report_path) as f:
                main_report = json.load(f)
            main_report["healthy_leaf_check"] = {k: healthy[k] for k in (
                "n_healthy_images", "fraction_with_any_predicted_lesion", "mean_predicted_lesion_area_percent",
                "severity_band_counts")}
            save_seg_report(main_report, report_path)
        logger.info("Healthy leaves: %d images, %.1f%% with any predicted lesion, mean predicted area %.2f%%",
                    healthy["n_healthy_images"], 100 * healthy["fraction_with_any_predicted_lesion"],
                    healthy["mean_predicted_lesion_area_percent"])


if __name__ == "__main__":
    main()
