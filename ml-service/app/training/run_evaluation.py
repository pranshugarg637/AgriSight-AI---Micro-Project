"""
Standalone evaluation entrypoint: loads a trained checkpoint and the dataset,
re-runs evaluation on the test split, and writes an evaluation_report.json.

Useful for re-evaluating a model without retraining, e.g. after collecting a
small manually-labeled real-world test set (see docs/evaluation.md).

Usage:
    python -m app.training.run_evaluation
    python -m app.training.run_evaluation --save-predictions
    python -m app.training.run_evaluation --dataset-path ../data/field_test --report-id field-test \
        --dataset-name "AgriSight field photos" --domain field --save-predictions

Every report appears on the Model Performance page (Research dashboard).
--report-id plantvillage-test (default) writes models/evaluation_report.json as before;
any other id writes models/reports/<id>.json so reports can be compared side by side.
--save-predictions also writes one line per test image (true, predicted, top-3)
so a confusion-matrix cell can list the exact misclassified images.

IMPORTANT for a separate test set (field photos, PlantDoc): its folder names must
be the same class names as the model (see models/class_names.json); use
--full-dataset so the whole folder is used as the test set instead of a 15% split.
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import torch
from torch.utils.data import DataLoader

from app.config import get_settings
from app.training.dataset import load_datasets, validate_dataset_structure
from app.training.model_factory import build_model
from app.training.evaluate import evaluate_model
from app.evaluation.reports import DEFAULT_REPORT_ID, save_report
from app.training.train import get_device

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)


def main():
    settings = get_settings()
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-path", type=str, default=str(settings.DATASET_PATH))
    parser.add_argument("--report-id", type=str, default=DEFAULT_REPORT_ID)
    parser.add_argument("--dataset-name", type=str, default=None)
    parser.add_argument("--domain", type=str, default=None, help="lab | field | external")
    parser.add_argument("--save-predictions", action="store_true")
    parser.add_argument("--full-dataset", action="store_true", help="evaluate on every image in --dataset-path (external test sets)")
    args = parser.parse_args()

    if not settings.MODEL_PATH.exists():
        raise FileNotFoundError(
            f"No trained model found at {settings.MODEL_PATH}. Run `python -m app.training.train` first."
        )
    if not settings.MODEL_CONFIG_PATH.exists():
        raise FileNotFoundError(f"Missing model config at {settings.MODEL_CONFIG_PATH}.")
    if not settings.CLASS_NAMES_PATH.exists():
        raise FileNotFoundError(f"Missing class names file at {settings.CLASS_NAMES_PATH}.")

    with open(settings.MODEL_CONFIG_PATH) as f:
        model_config = json.load(f)
    with open(settings.CLASS_NAMES_PATH) as f:
        class_names = json.load(f)

    dataset_path = Path(args.dataset_path)
    validate_dataset_structure(dataset_path)

    if args.full_dataset:
        from torchvision import datasets
        from app.training.dataset import build_transforms

        _, eval_tf = build_transforms(model_config["image_size"])
        test_set = datasets.ImageFolder(root=str(dataset_path), transform=eval_tf)
        loaded_class_names = test_set.classes
        unknown = [c for c in loaded_class_names if c not in class_names]
        if unknown:
            raise SystemExit(f"These folders are not model classes (rename or remove them): {unknown}")
        # Map the folder's label indices onto the model's class indices.
        remap = {i: class_names.index(c) for i, c in enumerate(loaded_class_names)}
        test_set.samples = [(p, remap[y]) for p, y in test_set.samples]
    else:
        _, _, test_set, loaded_class_names = load_datasets(
            dataset_path, model_config["image_size"], settings.VAL_SPLIT, settings.TEST_SPLIT
        )
    if not args.full_dataset and loaded_class_names != class_names:
        logger.warning(
            "Class names in dataset differ from saved class_names.json. "
            "Using the saved class_names.json ordering to match model output indices."
        )

    device = get_device()
    model = build_model(
        model_config["backbone"], num_classes=model_config["num_classes"],
        freeze_backbone=False, pretrained=False,
    )
    model.load_state_dict(torch.load(settings.MODEL_PATH, map_location=device))
    model.to(device)

    test_loader = DataLoader(test_set, batch_size=32, shuffle=False)
    report = evaluate_model(model, test_loader, class_names, device, return_predictions=args.save_predictions)
    predictions = report.pop("_predictions", None)
    import subprocess
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5).stdout.strip() or None
    except Exception:
        commit = None
    metadata = {
        "report_id": args.report_id,
        "dataset_name": args.dataset_name or ("PlantVillage" if args.report_id == DEFAULT_REPORT_ID else dataset_path.name),
        "dataset_path": dataset_path.name,
        "domain": args.domain or ("lab" if args.report_id == DEFAULT_REPORT_ID else None),
        "split": "all images" if args.full_dataset else "test (seed 42)",
        "model_version": model_config.get("model_version"),
        "backbone": model_config.get("backbone"),
        "evaluated_at": __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M"),
        "git_commit": commit,
    }
    path = save_report(report, args.report_id, predictions=predictions, metadata=metadata)
    logger.info("Report saved to %s", path)

    logger.info("Accuracy=%.4f Precision=%.4f Recall=%.4f F1=%.4f",
                report["accuracy"], report["precision_weighted"], report["recall_weighted"], report["f1_weighted"])


if __name__ == "__main__":
    main()
