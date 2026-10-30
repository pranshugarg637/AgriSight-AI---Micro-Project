"""
ONE command that fits and measures every reliability layer on YOUR model and
dataset, using the validation split for fitting and the test split for
measuring (never the other way round):

    cd ml-service
    python -m app.calibration.fit_all                     # full splits (slow on CPU: Grad-CAM per image)
    python -m app.calibration.fit_all --max-samples 2000  # quicker; the report states n
    python -m app.calibration.fit_all --junk-dir ../data/ood_junk   # + real non-leaf photos

Steps
  1. Temperature scaling + OOD gate (app.calibration.fit) -> model_config.json
  2. Conformal prediction sets (class-conditional, target 95%) -> model_config.json "conformal"
  3. Look-Check threshold: the on-leaf ratio below which only 1% of CORRECT
     validation predictions fall -> model_config.json "look_check"
  4. Risk-coverage / AURC on the test split for: softmax, temperature-scaled
     softmax, energy score, Look-Check ratio, and rank combinations
  5. Writes models/reports/reliability.json (shown on the Research dashboard)

Every number comes from this run. If a step makes things worse, the report
says so -- nothing is tuned on the test split.
"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import time
from pathlib import Path

import numpy as np

from app.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("fit_all")


def main(argv=None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset-path", type=Path, default=s.DATASET_PATH)
    ap.add_argument("--models-dir", type=Path, default=s.MODEL_PATH.parent)
    ap.add_argument("--max-samples", type=int, default=None, help="per split, for steps 1-2")
    ap.add_argument("--lookcheck-samples", type=int, default=2000, help="per split, for Look-Check (Grad-CAM is slow on CPU)")
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--junk-dir", type=Path, default=None)
    ap.add_argument("--skip-calibration", action="store_true", help="reuse an existing temperature/OOD fit")
    ap.add_argument("--figures-dir", type=Path, default=s.PROJECT_ROOT / "docs" / "figures")
    args = ap.parse_args(argv)

    if not args.dataset_path.exists():
        print(f"Dataset not found at {args.dataset_path}. Point --dataset-path at the PlantVillage folder (see docs/setup.md).")
        return 2

    import torch
    from PIL import Image
    from torchvision import transforms
    from app.calibration import fit as calib_fit
    from app.calibration.conformal import fit_conformal, evaluate_sets
    from app.calibration.risk_coverage import risk_coverage, rank_combine
    from app.calibration.temperature import softmax
    from app.inference.gradcam import GradCAM
    from app.inference.lookcheck import leaf_mask_for, on_target_ratio
    from app.inference.ood import energy_score
    from app.training.dataset import IMAGENET_MEAN, IMAGENET_STD
    from app.training.model_factory import build_model, get_target_layer

    t0 = time.time()
    models_dir = args.models_dir
    report = {"started_at": time.strftime("%Y-%m-%d %H:%M"), "dataset_path": str(args.dataset_path)}

    # 1. temperature + OOD
    if not args.skip_calibration:
        log.info("Step 1/5: temperature scaling + OOD gate")
        report["calibration"] = calib_fit.run(args.dataset_path, models_dir, args.figures_dir,
                                              max_samples=args.max_samples, junk_dir=args.junk_dir)
    cfg_path = models_dir / "model_config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    T = float(cfg.get("temperature", 1.0))
    class_names = json.loads((models_dir / "class_names.json").read_text(encoding="utf-8"))

    device = torch.device("cpu")
    model = build_model(cfg["backbone"], num_classes=cfg["num_classes"], freeze_backbone=False, pretrained=False)
    model.load_state_dict(torch.load(models_dir / "plant_disease_model.pt", map_location=device))
    model.eval()
    size = cfg["image_size"]
    preprocess = transforms.Compose([transforms.Resize((size, size)), transforms.ToTensor(), transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD)])

    val_items, test_items, ds_classes = calib_fit.load_split_items(args.dataset_path, args.max_samples, seed=0)
    if list(ds_classes) != list(class_names):
        print("Dataset class folders do not match models/class_names.json -- wrong dataset?")
        return 2

    def logits_for(items):
        imgs = [Image.open(p).convert("RGB") for p, _ in items]
        return calib_fit.compute_logits(model, imgs, preprocess, device), np.array([y for _, y in items])

    log.info("Step 2/5: conformal prediction (fit on %d validation images)", len(val_items))
    val_logits, y_val = logits_for(val_items)
    test_logits, y_test = logits_for(test_items)
    p_val, p_test = softmax(val_logits, T), softmax(test_logits, T)
    conformal = fit_conformal(p_val, y_val, class_names, alpha=args.alpha, class_conditional=True)
    conformal_eval = evaluate_sets(p_test, y_test, class_names, conformal)
    marginal = {**conformal, "class_qhat": {}}
    report["conformal"] = {
        "fit": {k: v for k, v in conformal.items() if k != "class_qhat"},
        "test_class_conditional": {k: v for k, v in conformal_eval.items() if k != "class_coverage"},
        "test_marginal_only": {k: v for k, v in evaluate_sets(p_test, y_test, class_names, marginal).items() if k != "class_coverage"},
        "test_class_coverage": conformal_eval["class_coverage"],
        "assumption": "Calibration and test images are exchangeable (both PlantVillage). Not guaranteed for field photos.",
    }

    log.info("Step 3/5: Look-Check (Grad-CAM on up to %d images per split)", args.lookcheck_samples)
    target = get_target_layer(model, cfg["backbone"])

    def look_ratios(items, logits):
        idx = np.arange(len(items))
        if args.lookcheck_samples and len(items) > args.lookcheck_samples:
            idx = np.sort(np.random.default_rng(1).choice(len(items), args.lookcheck_samples, replace=False))
        ratios = []
        for i in idx:
            img = Image.open(items[i][0]).convert("RGB")
            x = preprocess(img).unsqueeze(0)
            cam = GradCAM(model, target)
            try:
                heat = cam.generate(x, int(logits[i].argmax()))
            finally:
                cam.remove_hooks()
            r = on_target_ratio(heat, leaf_mask_for(img, heat.shape[0]))
            ratios.append(np.nan if r is None else r)
        return idx, np.array(ratios)

    v_idx, v_ratio = look_ratios(val_items, val_logits)
    v_correct = val_logits[v_idx].argmax(1) == y_val[v_idx]
    ok = v_ratio[v_correct & ~np.isnan(v_ratio)]
    leaf_thr = float(np.quantile(ok, 0.01)) if len(ok) else None
    t_idx, t_ratio = look_ratios(test_items, test_logits)
    t_correct = test_logits[t_idx].argmax(1) == y_test[t_idx]
    flagged = t_ratio < leaf_thr if leaf_thr is not None else np.zeros_like(t_ratio, dtype=bool)
    report["look_check"] = {
        "on_leaf_threshold": leaf_thr,
        "rule": "1st percentile of on-leaf ratio among CORRECT validation predictions",
        "n_val": int(len(v_idx)), "n_test": int(len(t_idx)),
        "test_flag_rate": float(flagged.mean()) if len(flagged) else None,
        "test_error_rate_flagged": float((~t_correct[flagged]).mean()) if flagged.any() else None,
        "test_error_rate_not_flagged": float((~t_correct[~flagged]).mean()) if (~flagged).any() else None,
        "test_share_of_errors_caught": float(flagged[~t_correct].mean()) if (~t_correct).any() else None,
        "note": "PlantVillage has plain backgrounds, so this mostly measures lab behaviour; re-run on a field set.",
    }

    log.info("Step 4/5: risk-coverage on the test split")
    sub_logits, sub_y = test_logits[t_idx], y_test[t_idx]
    correct = sub_logits.argmax(1) == sub_y
    softmax_raw = softmax(sub_logits, 1.0).max(1)
    softmax_T = softmax(sub_logits, T).max(1)
    neg_energy = -energy_score(sub_logits, T)
    look = np.nan_to_num(t_ratio, nan=0.0)
    report["risk_coverage_test"] = {
        "n": int(len(sub_y)),
        "softmax": risk_coverage(softmax_raw, correct),
        "softmax_temperature": risk_coverage(softmax_T, correct),
        "neg_energy": risk_coverage(neg_energy, correct),
        "look_check_ratio": risk_coverage(look, correct),
        "softmax_T+look_check": risk_coverage(rank_combine(softmax_T, look), correct),
        "softmax_T+energy+look_check": risk_coverage(rank_combine(softmax_T, neg_energy, look), correct),
        "how_to_read": "Lower AURC is better. Compare each signal with 'softmax_temperature'.",
    }

    log.info("Step 5/5: saving")
    backup = models_dir / "model_config.pre_fit_all.json"
    if not backup.exists():
        shutil.copyfile(cfg_path, backup)
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["conformal"] = {k: conformal[k] for k in ("method", "alpha", "qhat", "class_qhat", "class_conditional", "n_calibration")}
    if leaf_thr is not None:
        cfg["look_check"] = {"on_leaf_threshold": leaf_thr, "on_lesion_threshold": None, "fitted_on": "validation split"}
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    report["runtime_seconds"] = round(time.time() - t0, 1)
    out = models_dir / "reports" / "reliability.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k in ("conformal", "look_check")}, indent=2)[:4000])
    print(f"\nSaved {out}. Restart the ML service to use the new settings. Backup: {backup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
