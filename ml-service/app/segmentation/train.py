"""
Training entrypoint for the lesion-segmentation add-on.

Usage:
    python -m app.segmentation.train                                  # original MobileNetV2 U-Net
    python -m app.segmentation.train --arch attn_resunet --encoder resnet34
    python -m app.segmentation.train --dataset-path D:/data/segmentation --epochs 10 --batch-size 4

Steps:
  1. Validate data/segmentation/{images,masks} and pair files by name.
  2. Duplicate audit (exact + near-duplicates) -> models/seg_dataset_audit.json.
  3. Seeded, duplicate-aware train/val/test split (default 80/10/10), saved as
     models/seg_split_manifest.json. A later run with a different split is
     refused unless --overwrite-split is given, so models are always compared
     on the same test images.
  4. Phase 1: frozen encoder, train the decoder.
  5. Phase 2: unfreeze the encoder, fine-tune everything at lr/10.
     Both phases: AdamW (weight decay on conv weights only), optional L1
     penalty, gradient clipping, ReduceLROnPlateau on VALIDATION Dice and
     early stopping on VALIDATION Dice (higher = better).
  6. Save the model, lesion_seg_config.json, seg_training_metrics.json.
  7. Evaluate once on the held-out test split -> seg_evaluation_report.json.

The test split is never used for any choice (checkpoint, threshold, learning
rate, architecture). Defaults (256 px, batch 8) fit in ~8 GB RAM on CPU for
the original model; the attention ResNet-34 model is ~11x larger and should
be trained on a GPU (Colab / Kaggle, see docs/segmentation.md).
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
import random
import shutil
import time
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader

from app.config import get_settings
from app.segmentation.dataset import SegmentationDataset, validate_segmentation_dataset
from app.segmentation.evaluate import build_test_report, evaluate_segmentation, save_seg_report
from app.segmentation.losses import build_loss
from app.segmentation.model import (
    ARCH_ATTN_RESUNET, ARCH_UNET_MOBILENETV2, ENCODER_NAME, SUPPORTED_ARCHS, build_seg_model, count_parameters,
)
from app.segmentation.regularization import l1_penalty, optimizer_param_groups
from app.segmentation.split_audit import AUDIT_NAME, DEFAULT_NEAR_THRESHOLD, MANIFEST_NAME, resolve_split

logger = logging.getLogger(__name__)


def get_device() -> torch.device:
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def parse_rates(text) -> tuple[int, int, int]:
    if isinstance(text, (list, tuple)):
        return tuple(int(x) for x in text)
    return tuple(int(x) for x in str(text).split(",") if x.strip())


def output_paths(output_dir: Path | None = None) -> dict[str, Path]:
    """Where a run writes its files. Default = the serving paths from settings."""
    settings = get_settings()
    if output_dir is None:
        model_dir = settings.SEG_MODEL_PATH.parent
        model_path, config_path = settings.SEG_MODEL_PATH, settings.SEG_CONFIG_PATH
    else:
        model_dir = Path(output_dir)
        model_path, config_path = model_dir / "lesion_seg_model.pt", model_dir / "lesion_seg_config.json"
    return {
        "dir": model_dir,
        "model": model_path,
        "config": config_path,
        "training_metrics": model_dir / "seg_training_metrics.json",
        "report": model_dir / "seg_evaluation_report.json",
    }


def backup_existing_run(paths: dict[str, Path]) -> Path | None:
    """
    Copies an existing trained model + its reports to models/seg_backup_<time>/ before a new
    run overwrites them, so e.g. the original U-Net is not lost when the attention model is
    trained into the serving paths. Returns the backup folder, or None if there was nothing.
    """
    names = ("model", "config", "training_metrics", "report")
    existing = [paths[k] for k in names if Path(paths[k]).exists()]
    if not existing:
        return None
    backup = paths["dir"] / f"seg_backup_{time.strftime('%Y%m%d-%H%M%S')}"
    backup.mkdir(parents=True, exist_ok=True)
    for p in existing:
        shutil.copy2(p, backup / Path(p).name)
    logger.info("Backed up the previous segmentation model and reports to %s", backup)
    return backup


def _train_one_epoch(model, loader, criterion, optimizer, device, l1_lambda: float = 0.0,
                     grad_clip: float | None = None) -> tuple[float, float]:
    """Returns (mean data loss, mean L1 term). The L1 term is logged separately from the data loss."""
    model.train()
    total, total_l1, n = 0.0, 0.0, 0
    for images, masks in loader:
        images, masks = images.to(device), masks.to(device)
        optimizer.zero_grad()
        data_loss = criterion(model(images), masks)
        l1 = l1_penalty(model, l1_lambda)
        (data_loss + l1).backward()
        if grad_clip and grad_clip > 0:
            torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad], grad_clip)
        optimizer.step()
        total += float(data_loss.item()) * images.size(0)
        total_l1 += float(l1.item()) * images.size(0)
        n += images.size(0)
    return total / max(n, 1), total_l1 / max(n, 1)


def _train_phase(model, train_loader, val_loader, device, epochs, lr, patience, threshold, phase_name, *,
                 loss_name: str = "bce_dice", weight_decay: float = 0.0, l1_lambda: float = 0.0,
                 grad_clip: float | None = None, scheduler_patience: int = 2):
    criterion = build_loss(loss_name)
    optimizer = torch.optim.AdamW(optimizer_param_groups(model, weight_decay), lr=lr)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode="max", factor=0.5,
                                                           patience=scheduler_patience)

    best_dice, best_state, stale, history = -1.0, copy.deepcopy(model.state_dict()), 0, []
    for epoch in range(1, epochs + 1):
        t0 = time.time()
        train_loss, train_l1 = _train_one_epoch(model, train_loader, criterion, optimizer, device,
                                                l1_lambda, grad_clip)
        val_summary, val_loss = evaluate_segmentation(
            model, val_loader, device, threshold, compute_boundary=False, criterion=criterion)
        row = {
            "epoch": epoch, "train_loss": train_loss, "train_l1_penalty": train_l1, "val_loss": val_loss,
            "val_mean_dice": val_summary["mean_dice"], "val_micro_dice": val_summary["micro_dice"],
            "val_mean_iou": val_summary["mean_iou"], "val_micro_iou": val_summary["micro_iou"],
            "lr": optimizer.param_groups[0]["lr"], "seconds": round(time.time() - t0, 2),
        }
        history.append(row)
        logger.info("[%s] epoch %d/%d train_loss=%.4f l1=%.4f val_loss=%.4f val_dice=%.4f val_iou=%.4f lr=%.2e "
                    "(%.1fs)", phase_name, epoch, epochs, train_loss, train_l1, val_loss, row["val_mean_dice"],
                    row["val_mean_iou"], row["lr"], row["seconds"])
        scheduler.step(row["val_mean_dice"])

        if row["val_mean_dice"] > best_dice + 1e-4:
            best_dice, best_state, stale = row["val_mean_dice"], copy.deepcopy(model.state_dict()), 0
        else:
            stale += 1
            if stale >= patience:
                logger.info("[%s] Early stopping: no val Dice improvement for %d epochs.", phase_name, patience)
                break
    model.load_state_dict(best_state)
    return model, history, best_dice


def attn_arch_kwargs(*, encoder: str, decoder_dropout: float, head_dropout: float, aspp_dropout: float,
                     aspp_rates, use_attention_gates: bool = True, use_channel_attention: bool = True,
                     use_spatial_attention: bool = False, use_aspp: bool = True) -> dict:
    return {
        "encoder": encoder,
        "use_attention_gates": use_attention_gates,
        "use_channel_attention": use_channel_attention,
        "use_spatial_attention": use_spatial_attention,
        "use_aspp": use_aspp,
        "aspp_rates": list(parse_rates(aspp_rates)),
        "aspp_dropout": aspp_dropout,
        "decoder_dropout": decoder_dropout,
        "head_dropout": head_dropout,
    }


def train_segmentation(dataset_path: Path, *, epochs: int, fine_tune_epochs: int, lr: float, batch_size: int,
                       image_size: int, patience: int, threshold: float, num_workers: int = 0,
                       pretrained: bool = True, dataset_name: str | None = None, seed: int = 42,
                       val_split: float | None = None, test_split: float | None = None,
                       min_pairs: int = 10, arch: str = ARCH_UNET_MOBILENETV2, arch_kwargs: dict | None = None,
                       loss: str = "bce_dice", weight_decay: float | None = None, l1_lambda: float | None = None,
                       grad_clip: float | None = None, train_seed: int | None = None,
                       output_dir: Path | None = None, manifest_path: Path | None = None,
                       overwrite_split: bool = False, dedup: bool = True,
                       near_threshold: float = DEFAULT_NEAR_THRESHOLD, run_name: str | None = None) -> dict:
    """
    `seed` fixes the SPLIT; `train_seed` (default = seed) fixes weight init, shuffling and augmentation,
    so the ablation can repeat training with several seeds on one split.
    """
    settings = get_settings()
    val_split = settings.SEG_VAL_SPLIT if val_split is None else val_split
    test_split = settings.SEG_TEST_SPLIT if test_split is None else test_split
    weight_decay = settings.SEG_WEIGHT_DECAY if weight_decay is None else weight_decay
    l1_lambda = settings.SEG_L1_LAMBDA if l1_lambda is None else l1_lambda
    grad_clip = settings.SEG_GRAD_CLIP if grad_clip is None else grad_clip
    train_seed = seed if train_seed is None else train_seed
    if arch not in SUPPORTED_ARCHS:
        raise ValueError(f"Unknown --arch {arch!r}. Choose one of {SUPPORTED_ARCHS}.")
    arch_kwargs = dict(arch_kwargs or {}) if arch == ARCH_ATTN_RESUNET else {}

    paths = output_paths(output_dir)
    paths["dir"].mkdir(parents=True, exist_ok=True)
    manifest_path = Path(manifest_path) if manifest_path else paths["dir"] / MANIFEST_NAME

    report = validate_segmentation_dataset(Path(dataset_path), min_pairs=min_pairs)
    pairs = report.pop("pairs")
    train_pairs, val_pairs, test_pairs, manifest = resolve_split(
        pairs, dataset_path=Path(dataset_path), val_split=val_split, test_split=test_split, seed=seed,
        manifest_path=manifest_path, audit_path=manifest_path.parent / AUDIT_NAME, dedup=dedup,
        near_threshold=near_threshold, overwrite_split=overwrite_split)
    logger.info("Split sizes -> train=%d val=%d test=%d (manifest: %s)", len(train_pairs), len(val_pairs),
                len(test_pairs), manifest_path)

    set_seed(train_seed)
    device = get_device()
    logger.info("Using device: %s", device)
    if arch == ARCH_ATTN_RESUNET and device.type == "cpu":
        logger.warning("Training the attention ResNet U-Net on CPU will be SLOW (about 11x the parameters of the "
                       "MobileNetV2 U-Net). Use a GPU (Google Colab / Kaggle) for real runs; see "
                       "docs/segmentation.md.")
    generator = torch.Generator().manual_seed(train_seed)
    train_loader = DataLoader(SegmentationDataset(train_pairs, image_size, train=True),
                              batch_size=batch_size, shuffle=True, num_workers=num_workers,
                              drop_last=len(train_pairs) > batch_size, generator=generator)
    val_loader = DataLoader(SegmentationDataset(val_pairs, image_size, train=False),
                            batch_size=batch_size, shuffle=False, num_workers=num_workers)

    model = build_seg_model(arch, pretrained_encoder=pretrained, freeze_encoder=True, **arch_kwargs).to(device)
    n_params = count_parameters(model)
    phase_kwargs = dict(loss_name=loss, weight_decay=weight_decay, l1_lambda=l1_lambda, grad_clip=grad_clip)
    t_start = time.time()
    model, phase1, _ = _train_phase(model, train_loader, val_loader, device, epochs, lr, patience,
                                    threshold, "decoder-training", **phase_kwargs)
    model.set_encoder_trainable(True)
    model, phase2, best_val_dice = _train_phase(model, train_loader, val_loader, device, fine_tune_epochs,
                                                lr / 10, patience, threshold, "fine-tuning", **phase_kwargs)
    train_seconds = time.time() - t_start

    backup_dir = backup_existing_run(paths) if output_dir is None else None
    torch.save(model.state_dict(), paths["model"])
    hyperparameters = {
        "epochs": epochs, "fine_tune_epochs": fine_tune_epochs, "lr": lr, "fine_tune_lr": lr / 10,
        "batch_size": batch_size, "patience": patience, "optimizer": "AdamW",
        "weight_decay": weight_decay, "weight_decay_applies_to": "conv/linear weights only (not BN, not bias)",
        "l1_lambda": l1_lambda, "l1_applies_to": "conv weights only", "grad_clip_max_norm": grad_clip,
        "lr_scheduler": "ReduceLROnPlateau(mode=max on val mean Dice, factor=0.5, patience=2)",
        "early_stopping": f"val mean Dice, patience {patience}", "loss": loss, "train_seed": train_seed,
    }
    seg_config = {
        "task": "lesion_segmentation",
        "architecture": "unet" if arch == ARCH_UNET_MOBILENETV2 else "attention_resnet_unet",
        "architecture_variant": arch,
        "encoder": ENCODER_NAME if arch == ARCH_UNET_MOBILENETV2 else arch_kwargs.get("encoder", "resnet34"),
        "arch_kwargs": arch_kwargs,
        "n_parameters": n_params,
        "image_size": image_size,
        "threshold": threshold,
        "model_version": settings.SEG_MODEL_VERSION,
        "dataset_name": dataset_name or Path(dataset_path).name,
        "seed": seed,
        "val_split": val_split,
        "test_split": test_split,
        "split_sizes": {"train": len(train_pairs), "val": len(val_pairs), "test": len(test_pairs)},
        "split_manifest": str(manifest_path),
        "dedup_grouping": dedup,
        "pretrained_encoder": pretrained,
        "hyperparameters": hyperparameters,
        "run_name": run_name,
        "previous_model_backup": str(backup_dir) if backup_dir else None,
        "trained_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open(paths["config"], "w") as f:
        json.dump(seg_config, f, indent=2)

    training_metrics = {
        "dataset_report": report,
        "architecture_variant": arch,
        "hyperparameters": hyperparameters,
        "decoder_training_history": phase1,
        "fine_tuning_history": phase2,
        "best_val_mean_dice": best_val_dice,
        "train_seconds": round(train_seconds, 1),
        "device": str(device),
    }
    with open(paths["training_metrics"], "w") as f:
        json.dump(training_metrics, f, indent=2)

    logger.info("Evaluating on the held-out test split ...")
    test_report = build_test_report(model, test_pairs, seg_config, device, threshold,
                                    batch_size=batch_size, num_workers=num_workers)
    save_seg_report(test_report, paths["report"])
    m = test_report["metrics"]
    logger.info("Test Dice (mean/micro): %.4f / %.4f   IoU (mean/micro): %.4f / %.4f",
                m["mean_dice"], m["micro_dice"], m["mean_iou"], m["micro_iou"])
    logger.info("Artifacts saved to %s", paths["dir"])
    return {"config": seg_config, "training_metrics": training_metrics, "test_report": test_report,
            "model": model, "paths": paths, "device": device}


def add_training_args(parser: argparse.ArgumentParser) -> None:
    """Shared by train.py and run_ablation.py."""
    s = get_settings()
    parser.add_argument("--dataset-path", type=str, default=str(s.SEG_DATASET_PATH))
    parser.add_argument("--dataset-name", type=str, default=None,
                        help="Name recorded in reports, e.g. 'Leaf Disease Kaggle' (default: folder name)")
    parser.add_argument("--epochs", type=int, default=s.SEG_NUM_EPOCHS, help="phase 1 (frozen encoder) epochs")
    parser.add_argument("--fine-tune-epochs", type=int, default=max(5, s.SEG_NUM_EPOCHS // 2))
    parser.add_argument("--lr", type=float, default=s.SEG_LEARNING_RATE)
    parser.add_argument("--batch-size", type=int, default=s.SEG_BATCH_SIZE)
    parser.add_argument("--image-size", type=int, default=s.SEG_IMAGE_SIZE)
    parser.add_argument("--patience", type=int, default=s.SEG_EARLY_STOPPING_PATIENCE)
    parser.add_argument("--threshold", type=float, default=s.SEG_THRESHOLD)
    parser.add_argument("--num-workers", type=int, default=0, help="0 is safest on Windows")
    parser.add_argument("--seed", type=int, default=42, help="fixes the train/val/test split")
    parser.add_argument("--val-split", type=float, default=s.SEG_VAL_SPLIT)
    parser.add_argument("--test-split", type=float, default=s.SEG_TEST_SPLIT)
    parser.add_argument("--overwrite-split", action="store_true",
                        help="replace an existing models/seg_split_manifest.json with a new split")
    parser.add_argument("--no-dedup", action="store_true", help="skip the duplicate audit / grouping")
    parser.add_argument("--near-threshold", type=float, default=DEFAULT_NEAR_THRESHOLD,
                        help="near-duplicate cut-off: mean grey-level difference of 32x32 thumbnails (-1 = off)")
    parser.add_argument("--weight-decay", type=float, default=s.SEG_WEIGHT_DECAY)
    parser.add_argument("--l1", type=float, default=s.SEG_L1_LAMBDA, help="L1 penalty on conv weights (0 = off)")
    parser.add_argument("--grad-clip", type=float, default=s.SEG_GRAD_CLIP, help="max grad norm (0 = off)")
    parser.add_argument("--loss", choices=("bce_dice", "bce_focal_tversky"), default=s.SEG_LOSS)
    parser.add_argument("--encoder", choices=("resnet18", "resnet34", "resnet50"), default=s.SEG_ENCODER)
    parser.add_argument("--decoder-dropout", type=float, default=s.SEG_DECODER_DROPOUT)
    parser.add_argument("--head-dropout", type=float, default=s.SEG_HEAD_DROPOUT)
    parser.add_argument("--aspp-dropout", type=float, default=s.SEG_ASPP_DROPOUT)
    parser.add_argument("--aspp-rates", type=str, default=s.SEG_ASPP_RATES, help="three rates, e.g. 6,12,18 or 1,2,4")
    parser.add_argument("--no-pretrained", action="store_true",
                        help="Start the encoder from random weights (no download). Expect worse results.")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Train the lesion-segmentation model.")
    parser.add_argument("--arch", choices=SUPPORTED_ARCHS, default=settings.SEG_ARCH)
    parser.add_argument("--no-attention-gates", action="store_true", help="attn_resunet: plain skip connections")
    parser.add_argument("--no-channel-attention", action="store_true", help="attn_resunet: no CA block")
    parser.add_argument("--spatial-attention", action="store_true", help="attn_resunet: add the CBAM spatial branch")
    parser.add_argument("--no-aspp", action="store_true", help="attn_resunet: plain conv bottleneck instead of ASPP")
    parser.add_argument("--train-seed", type=int, default=None, help="weights/augmentation seed (default = --seed)")
    parser.add_argument("--output-dir", type=str, default=None,
                        help="write the model and reports here instead of the serving paths in models/")
    add_training_args(parser)
    args = parser.parse_args()

    arch_kwargs = None
    if args.arch == ARCH_ATTN_RESUNET:
        arch_kwargs = attn_arch_kwargs(
            encoder=args.encoder, decoder_dropout=args.decoder_dropout, head_dropout=args.head_dropout,
            aspp_dropout=args.aspp_dropout, aspp_rates=args.aspp_rates,
            use_attention_gates=not args.no_attention_gates, use_channel_attention=not args.no_channel_attention,
            use_spatial_attention=args.spatial_attention, use_aspp=not args.no_aspp)

    train_segmentation(
        Path(args.dataset_path), epochs=args.epochs, fine_tune_epochs=args.fine_tune_epochs, lr=args.lr,
        batch_size=args.batch_size, image_size=args.image_size, patience=args.patience,
        threshold=args.threshold, num_workers=args.num_workers, pretrained=not args.no_pretrained,
        dataset_name=args.dataset_name, seed=args.seed, val_split=args.val_split, test_split=args.test_split,
        arch=args.arch, arch_kwargs=arch_kwargs, loss=args.loss, weight_decay=args.weight_decay,
        l1_lambda=args.l1, grad_clip=args.grad_clip, train_seed=args.train_seed,
        output_dir=Path(args.output_dir) if args.output_dir else None, overwrite_split=args.overwrite_split,
        dedup=not args.no_dedup, near_threshold=args.near_threshold,
    )


if __name__ == "__main__":
    main()
