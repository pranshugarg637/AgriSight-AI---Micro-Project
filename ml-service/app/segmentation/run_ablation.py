"""
Ablation study for the lesion-segmentation models.

Trains and evaluates every variant on the SAME split (models/seg_split_manifest.json)
with the SAME epoch budget, for several training seeds, then writes:

    models/seg_ablation_results.json   all numbers, per run and aggregated
    models/seg_ablation_results.csv    one row per variant (mean +/- std over seeds)
    models/seg_ablation_results.md     the same table in Markdown, ready for docs / the paper

Variants
    A  unet_mobilenetv2 (original baseline)
    B  ResNet U-Net, no attention gates, no CA, no ASPP (plain conv bottleneck)
    C  B + attention gates
    D  C + channel attention
    E  D + ASPP bridge  = full attn_resunet
    F  E with dropout = 0 and weight decay = 0   (what the regularisation does)
    G  E + L1 penalty
    H  E + Focal-Tversky loss
    I  E with ASPP rates (1, 2, 4) instead of (6, 12, 18)

Statistics
    * 95% bootstrap CI (2,000 resamples over test images) of mean Dice per variant,
      on per-image Dice averaged over seeds.
    * CONFIRMATORY (fixed before any test result was seen): E vs A, paired on
      the same test images: mean difference + bootstrap CI (effect size) and a
      Wilcoxon signed-rank test.
    * EXPLORATORY: every other comparison (incremental B->C->D->E, F/G/H/I vs E,
      each variant vs A). Treat their p-values as descriptive.
    * Choices such as the ASPP rates (E vs I) must be made on VALIDATION Dice
      (`best_val_mean_dice`), never on the test numbers in this file.

Runs are resumable: a run whose report already exists is loaded, not retrained
(use --force to retrain). Long runs belong on a GPU (Colab / Kaggle).

Usage:
    python -m app.segmentation.run_ablation --seeds 42,43,44
    python -m app.segmentation.run_ablation --variants A,E --seeds 42 --epochs 15 --fine-tune-epochs 15
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import time
from pathlib import Path

import numpy as np
import torch

from app.config import get_settings
from app.segmentation.model import ARCH_ATTN_RESUNET, ARCH_UNET_MOBILENETV2
from app.segmentation.split_audit import MANIFEST_NAME
from app.segmentation.stats import bootstrap_ci, paired_comparison
from app.segmentation.train import add_training_args, attn_arch_kwargs, get_device, train_segmentation

logger = logging.getLogger(__name__)

CONFIRMATORY = [("A", "E")]
EXPLORATORY = [("B", "C"), ("C", "D"), ("D", "E"), ("E", "F"), ("E", "G"), ("E", "H"), ("E", "I"),
               ("A", "B"), ("A", "C"), ("A", "D"), ("A", "F"), ("A", "G"), ("A", "H"), ("A", "I")]
METRIC_KEYS = ("mean_dice", "micro_dice", "mean_iou", "micro_iou", "micro_precision", "micro_recall",
               "mean_boundary_f1")
SIZE_BUCKETS = ("small", "medium", "large")


def variant_specs(args) -> dict[str, dict]:
    """Builds the 9 variants from the shared CLI defaults."""
    def attn(**overrides):
        kw = attn_arch_kwargs(encoder=args.encoder, decoder_dropout=args.decoder_dropout,
                              head_dropout=args.head_dropout, aspp_dropout=args.aspp_dropout,
                              aspp_rates=args.aspp_rates)
        kw.update(overrides)
        return kw

    base = {"loss": args.loss, "weight_decay": args.weight_decay, "l1_lambda": 0.0}
    no_attn = dict(use_attention_gates=False, use_channel_attention=False, use_aspp=False)
    return {
        "A": {**base, "arch": ARCH_UNET_MOBILENETV2, "arch_kwargs": None,
              "description": "U-Net, MobileNetV2 encoder (original baseline)"},
        "B": {**base, "arch": ARCH_ATTN_RESUNET, "arch_kwargs": attn(**no_attn),
              "description": f"U-Net, {args.encoder} encoder, plain bottleneck"},
        "C": {**base, "arch": ARCH_ATTN_RESUNET,
              "arch_kwargs": attn(use_attention_gates=True, use_channel_attention=False, use_aspp=False),
              "description": "B + attention gates"},
        "D": {**base, "arch": ARCH_ATTN_RESUNET,
              "arch_kwargs": attn(use_attention_gates=True, use_channel_attention=True, use_aspp=False),
              "description": "C + channel attention"},
        "E": {**base, "arch": ARCH_ATTN_RESUNET, "arch_kwargs": attn(),
              "description": "D + ASPP bridge (full attention ResNet U-Net)"},
        "F": {**base, "arch": ARCH_ATTN_RESUNET, "weight_decay": 0.0,
              "arch_kwargs": attn(decoder_dropout=0.0, head_dropout=0.0, aspp_dropout=0.0),
              "description": "E without dropout and weight decay"},
        "G": {**base, "arch": ARCH_ATTN_RESUNET, "arch_kwargs": attn(), "l1_lambda": args.l1_for_g,
              "description": f"E + L1 penalty ({args.l1_for_g:g})"},
        "H": {**base, "arch": ARCH_ATTN_RESUNET, "arch_kwargs": attn(), "loss": "bce_focal_tversky",
              "description": "E + Focal-Tversky loss"},
        "I": {**base, "arch": ARCH_ATTN_RESUNET, "arch_kwargs": attn(aspp_rates=[1, 2, 4]),
              "description": "E with ASPP rates (1, 2, 4)"},
    }


@torch.no_grad()
def time_inference(model, device, image_size: int, n: int = 20, warmup: int = 3) -> float:
    """Mean seconds per image (batch 1) at image_size x image_size."""
    model.eval().to(device)
    x = torch.randn(1, 3, image_size, image_size, device=device)
    for _ in range(warmup):
        model(x)
    if device.type == "cuda":
        torch.cuda.synchronize()
    t0 = time.perf_counter()
    for _ in range(n):
        model(x)
    if device.type == "cuda":
        torch.cuda.synchronize()
    return (time.perf_counter() - t0) / n


def run_one(variant: str, spec: dict, seed: int, args, root: Path, manifest_path: Path) -> dict:
    run_dir = root / variant / f"seed_{seed}"
    report_path = run_dir / "seg_evaluation_report.json"
    if report_path.exists() and not args.force:
        logger.info("[%s seed %d] already done, loading %s", variant, seed, report_path)
        return load_run(run_dir)

    device = get_device()
    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats()
    result = train_segmentation(
        Path(args.dataset_path), epochs=args.epochs, fine_tune_epochs=args.fine_tune_epochs, lr=args.lr,
        batch_size=args.batch_size, image_size=args.image_size, patience=args.patience, threshold=args.threshold,
        num_workers=args.num_workers, pretrained=not args.no_pretrained, dataset_name=args.dataset_name,
        seed=args.seed, val_split=args.val_split, test_split=args.test_split, arch=spec["arch"],
        arch_kwargs=spec["arch_kwargs"], loss=spec["loss"], weight_decay=spec["weight_decay"],
        l1_lambda=spec["l1_lambda"], grad_clip=args.grad_clip, train_seed=seed, output_dir=run_dir,
        manifest_path=manifest_path, overwrite_split=args.overwrite_split, dedup=not args.no_dedup,
        near_threshold=args.near_threshold, run_name=f"ablation-{variant}-seed{seed}",
    )
    extra = {
        "variant": variant,
        "seed": seed,
        "peak_gpu_memory_mb": (torch.cuda.max_memory_allocated() / 2 ** 20) if device.type == "cuda" else None,
        "train_device": str(device),
    }
    model = result["model"]
    extra["gpu_seconds_per_image"] = time_inference(model, device, args.image_size) if device.type == "cuda" else None
    extra["cpu_seconds_per_image"] = time_inference(model, torch.device("cpu"), args.image_size)
    with open(run_dir / "ablation_run_info.json", "w") as f:
        json.dump(extra, f, indent=2)
    del model, result
    if device.type == "cuda":
        torch.cuda.empty_cache()
    return load_run(run_dir)


def load_run(run_dir: Path) -> dict:
    def read(name):
        p = run_dir / name
        return json.loads(p.read_text()) if p.exists() else {}
    return {
        "dir": str(run_dir),
        "config": read("lesion_seg_config.json"),
        "training": read("seg_training_metrics.json"),
        "report": read("seg_evaluation_report.json"),
        "info": read("ablation_run_info.json"),
    }


def _mean_std(values) -> dict:
    vals = [v for v in values if v is not None]
    if not vals:
        return {"mean": None, "std": None, "n": 0}
    arr = np.asarray(vals, dtype=np.float64)
    return {"mean": float(arr.mean()), "std": float(arr.std(ddof=1)) if arr.size > 1 else 0.0, "n": int(arr.size)}


def seed_averaged_dice(runs: list[dict]) -> tuple[list[str], np.ndarray]:
    """Per-image Dice averaged over seeds, aligned by image name."""
    tables = [{r["name"]: r["dice"] for r in run["report"]["per_image"]} for run in runs]
    names = sorted(set.intersection(*(set(t) for t in tables)))
    return names, np.array([np.mean([t[n] for t in tables]) for n in names])


def aggregate(variant: str, spec: dict, runs: list[dict], n_resamples: int) -> dict:
    metrics = [r["report"]["metrics"] for r in runs]
    out = {
        "variant": variant,
        "description": spec["description"],
        "architecture_variant": spec["arch"],
        "arch_kwargs": spec["arch_kwargs"],
        "loss": spec["loss"],
        "weight_decay": spec["weight_decay"],
        "l1_lambda": spec["l1_lambda"],
        "seeds": [r["info"].get("seed", r["config"].get("hyperparameters", {}).get("train_seed")) for r in runs],
        "n_test_images": metrics[0]["n_images"] if metrics else None,
        "n_parameters": runs[0]["config"].get("n_parameters") if runs else None,
        "test": {k: _mean_std([m.get(k) for m in metrics]) for k in METRIC_KEYS},
        "test_by_lesion_size_mean_dice": {
            b: _mean_std([m["by_lesion_size"][b]["mean_dice"] for m in metrics]) for b in SIZE_BUCKETS},
        "test_worst_image_dice": _mean_std([m["dice_distribution"]["min"] for m in metrics]),
        "val_best_mean_dice": _mean_std([r["training"].get("best_val_mean_dice") for r in runs]),
        "train_seconds": _mean_std([r["training"].get("train_seconds") for r in runs]),
        "cpu_seconds_per_image": _mean_std([r["info"].get("cpu_seconds_per_image") for r in runs]),
        "gpu_seconds_per_image": _mean_std([r["info"].get("gpu_seconds_per_image") for r in runs]),
        "peak_gpu_memory_mb": _mean_std([r["info"].get("peak_gpu_memory_mb") for r in runs]),
        "per_seed_mean_dice_ci": [
            {"seed": r["info"].get("seed"),
             **bootstrap_ci([x["dice"] for x in r["report"]["per_image"]], n_resamples=n_resamples)}
            for r in runs],
    }
    names, dice = seed_averaged_dice(runs)
    out["seed_averaged_mean_dice_ci"] = bootstrap_ci(dice, n_resamples=n_resamples)
    return out


def compare(a: str, b: str, runs_by_variant: dict, n_resamples: int, kind: str) -> dict | None:
    if a not in runs_by_variant or b not in runs_by_variant:
        return None
    names_a, dice_a = seed_averaged_dice(runs_by_variant[a])
    names_b, dice_b = seed_averaged_dice(runs_by_variant[b])
    if names_a != names_b:
        raise RuntimeError(f"Variants {a} and {b} were evaluated on different test images; re-run on one split.")
    res = paired_comparison(dice_a, dice_b, names=names_a, n_resamples=n_resamples)
    return {"a": a, "b": b, "kind": kind, "metric": "per-image Dice averaged over seeds", **res}


def _fmt(ms: dict, digits: int = 3) -> str:
    if not ms or ms.get("mean") is None:
        return "—"
    return f"{ms['mean']:.{digits}f} ± {ms['std']:.{digits}f}"


def render_markdown(results: dict) -> str:
    lines = [
        "| Variant | Description | Params (M) | Val Dice | Test mean Dice | 95% CI (seed-avg) | Micro Dice | "
        "Mean IoU | Precision | Recall | Boundary F1 | Small-lesion Dice | Worst image | CPU s/img |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for v in results["variants"].values():
        ci = v["seed_averaged_mean_dice_ci"]
        ci_txt = f"{ci['ci_low']:.3f}–{ci['ci_high']:.3f}" if ci.get("ci_low") is not None else "—"
        params = f"{v['n_parameters'] / 1e6:.1f}" if v.get("n_parameters") else "—"
        t = v["test"]
        lines.append(
            f"| {v['variant']} | {v['description']} | {params} | {_fmt(v['val_best_mean_dice'])} | "
            f"{_fmt(t['mean_dice'])} | {ci_txt} | {_fmt(t['micro_dice'])} | {_fmt(t['mean_iou'])} | "
            f"{_fmt(t['micro_precision'])} | {_fmt(t['micro_recall'])} | {_fmt(t['mean_boundary_f1'])} | "
            f"{_fmt(v['test_by_lesion_size_mean_dice']['small'])} | {_fmt(v['test_worst_image_dice'])} | "
            f"{_fmt(v['cpu_seconds_per_image'], 4)} |")
    lines.append("")
    lines.append(f"Seeds: {results['seeds']}. Test images: {results['n_test_images']}. "
                 "Values are mean ± std over seeds; the CI is a bootstrap over test images of seed-averaged "
                 "per-image Dice.")
    lines.append("")
    lines.append("| Comparison | Kind | Mean Dice difference (b − a) | 95% CI | Wilcoxon p | b better / a better |")
    lines.append("|---|---|---|---|---|---|")
    for c in results["comparisons"]:
        d = c["mean_difference_b_minus_a"]
        p = c["wilcoxon"]["p_value"]
        lines.append(f"| {c['b']} vs {c['a']} | {c['kind']} | {d['mean']:+.4f} | {d['ci_low']:+.4f} to "
                     f"{d['ci_high']:+.4f} | {'—' if p is None else f'{p:.4g}'} | {c['n_b_better']} / "
                     f"{c['n_a_better']} |")
    return "\n".join(lines) + "\n"


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Ablation study for the lesion-segmentation models.")
    parser.add_argument("--seeds", type=str, default="42,43,44", help="training seeds (the split stays fixed)")
    parser.add_argument("--variants", type=str, default="A,B,C,D,E,F,G,H,I")
    parser.add_argument("--output-root", type=str, default=str(settings.SEG_MODEL_PATH.parent / "ablation"))
    parser.add_argument("--results-path", type=str, default=str(settings.SEG_MODEL_PATH.parent / "seg_ablation_results"),
                        help="path prefix for .json / .csv / .md results")
    parser.add_argument("--l1-for-g", type=float, default=1e-6, help="L1 strength used by variant G")
    parser.add_argument("--bootstrap", type=int, default=2000)
    parser.add_argument("--force", action="store_true", help="retrain runs that already have a report")
    add_training_args(parser)
    args = parser.parse_args()

    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    wanted = [v.strip().upper() for v in args.variants.split(",") if v.strip()]
    specs = variant_specs(args)
    unknown = set(wanted) - set(specs)
    if unknown:
        raise SystemExit(f"Unknown variants {sorted(unknown)}; choose from {sorted(specs)}")
    root = Path(args.output_root)
    manifest_path = settings.SEG_MODEL_PATH.parent / MANIFEST_NAME  # the same split as the served model

    runs_by_variant: dict[str, list[dict]] = {}
    for seed in seeds:
        for v in wanted:
            logger.info("=== Variant %s (%s), seed %d ===", v, specs[v]["description"], seed)
            runs_by_variant.setdefault(v, []).append(run_one(v, specs[v], seed, args, root, manifest_path))

    variants = {v: aggregate(v, specs[v], runs_by_variant[v], args.bootstrap) for v in wanted}
    comparisons = []
    for kind, pairs in (("confirmatory", CONFIRMATORY), ("exploratory", EXPLORATORY)):
        for a, b in pairs:
            c = compare(a, b, runs_by_variant, args.bootstrap, kind)
            if c:
                comparisons.append(c)
    n_test = next(iter(variants.values()))["n_test_images"] if variants else None
    results = {
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "seeds": seeds,
        "split_manifest": str(manifest_path),
        "n_test_images": n_test,
        "epochs": args.epochs, "fine_tune_epochs": args.fine_tune_epochs, "image_size": args.image_size,
        "notes": [
            "Every number here was produced by this script from the run folders under output_root.",
            "Confirmatory: E vs A only. Everything else is exploratory.",
            "Choose settings (e.g. ASPP rates, E vs I) by val_best_mean_dice, not by the test numbers.",
        ],
        "variants": variants,
        "comparisons": comparisons,
    }
    prefix = Path(args.results_path)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    with open(prefix.with_suffix(".json"), "w") as f:
        json.dump(results, f, indent=2)
    with open(prefix.with_suffix(".csv"), "w", newline="") as f:
        w = csv.writer(f)
        header = ["variant", "description", "n_parameters", "val_best_mean_dice_mean", "val_best_mean_dice_std"]
        for k in METRIC_KEYS:
            header += [f"test_{k}_mean", f"test_{k}_std"]
        header += ["seed_avg_mean_dice_ci_low", "seed_avg_mean_dice_ci_high", "small_lesion_dice_mean",
                   "worst_image_dice_mean", "train_seconds_mean", "cpu_s_per_image", "gpu_s_per_image",
                   "peak_gpu_memory_mb"]
        w.writerow(header)
        for v in variants.values():
            row = [v["variant"], v["description"], v["n_parameters"], v["val_best_mean_dice"]["mean"],
                   v["val_best_mean_dice"]["std"]]
            for k in METRIC_KEYS:
                row += [v["test"][k]["mean"], v["test"][k]["std"]]
            ci = v["seed_averaged_mean_dice_ci"]
            row += [ci["ci_low"], ci["ci_high"], v["test_by_lesion_size_mean_dice"]["small"]["mean"],
                    v["test_worst_image_dice"]["mean"], v["train_seconds"]["mean"],
                    v["cpu_seconds_per_image"]["mean"], v["gpu_seconds_per_image"]["mean"],
                    v["peak_gpu_memory_mb"]["mean"]]
            w.writerow(row)
    prefix.with_suffix(".md").write_text(render_markdown(results))
    logger.info("Ablation results written to %s.{json,csv,md}", prefix)


if __name__ == "__main__":
    main()
