"""
Attention-map figures for the paper (qualitative only).

For N test images it draws one row each:
    input | ground-truth mask | predicted mask | attention-gate map at stem, layer1, layer2, layer3

and saves models/figures/attention_maps.png and .pdf. These pictures show
WHERE the gates let information through; they are illustrations, not
evidence that the model is correct (use the Dice tables for that).

Usage (after training an attn_resunet with attention gates):
    python -m app.segmentation.visualize --n 8
    python -m app.segmentation.visualize --n 6 --model-dir models/ablation/E/seed_42 --pick worst
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image

from app.config import get_settings
from app.segmentation.dataset import load_mask
from app.segmentation.evaluate import load_trained_model, test_pairs_for_config
from app.segmentation.model import ARCH_ATTN_RESUNET, arch_from_config
from app.training.dataset import IMAGENET_MEAN, IMAGENET_STD

logger = logging.getLogger(__name__)

LEVELS = ("stem", "layer1", "layer2", "layer3")
CAPTION = "Qualitative illustration only: attention-gate coefficients (0-1), not evidence of correctness."


@torch.no_grad()
def attention_maps_for(model, image: Image.Image, image_size: int, device, threshold: float):
    """Returns (rgb uint8, predicted mask bool, {level: alpha map upsampled to image_size})."""
    from torchvision.transforms import functional as TF

    rgb = image.convert("RGB").resize((image_size, image_size), Image.BILINEAR)
    x = TF.normalize(TF.to_tensor(rgb), IMAGENET_MEAN, IMAGENET_STD).unsqueeze(0).to(device)
    model.return_attention = True
    try:
        prob = torch.sigmoid(model(x))[0, 0].cpu().numpy()
        maps = {k: F.interpolate(v, size=(image_size, image_size), mode="bilinear", align_corners=False)[0, 0]
                .cpu().numpy() for k, v in model.last_attention_maps.items()}
    finally:
        model.return_attention = False
        model.last_attention_maps = {}
    return np.array(rgb), prob >= threshold, maps


def save_figure(rows: list[dict], out_dir: Path, title: str) -> list[Path]:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as e:
        raise SystemExit("matplotlib is needed for figures: pip install matplotlib") from e

    cols = ["Input", "Ground truth", "Prediction"] + [f"Attention: {k}" for k in LEVELS]
    fig, axes = plt.subplots(len(rows), len(cols), figsize=(2.1 * len(cols), 2.2 * len(rows)), squeeze=False)
    for r, row in enumerate(rows):
        panels = [row["rgb"], row["gt"], row["pred"]] + [row["maps"].get(k) for k in LEVELS]
        for c, panel in enumerate(panels):
            ax = axes[r][c]
            ax.axis("off")
            if r == 0:
                ax.set_title(cols[c], fontsize=8)
            if panel is None:
                continue
            if c == 0:
                ax.imshow(panel)
            elif c in (1, 2):
                ax.imshow(panel, cmap="gray", vmin=0, vmax=1)
            else:
                ax.imshow(row["rgb"])
                ax.imshow(panel, cmap="jet", alpha=0.45, vmin=0, vmax=1)
        axes[r][0].text(-0.05, 0.5, f"{row['name']}\nDice {row['dice']:.3f}", transform=axes[r][0].transAxes,
                        ha="right", va="center", fontsize=7)
    fig.suptitle(title, fontsize=9)
    fig.text(0.5, 0.005, CAPTION, ha="center", fontsize=7)
    fig.tight_layout(rect=(0.04, 0.02, 1, 0.97))
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = [out_dir / "attention_maps.png", out_dir / "attention_maps.pdf"]
    fig.savefig(paths[0], dpi=200)
    fig.savefig(paths[1])
    plt.close(fig)
    return paths


def _dice(pred: np.ndarray, true: np.ndarray) -> float:
    tp = float((pred & true).sum())
    denom = float(pred.sum() + true.sum())
    return 1.0 if denom == 0 else 2 * tp / denom


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Save attention-gate figures for test images.")
    parser.add_argument("--n", type=int, default=8)
    parser.add_argument("--pick", choices=("first", "random", "worst", "best"), default="random",
                        help="which test images to show (random uses a fixed seed)")
    parser.add_argument("--model-dir", type=str, default=None, help="default: serving model in models/")
    parser.add_argument("--dataset-path", type=str, default=str(settings.SEG_DATASET_PATH))
    parser.add_argument("--out-dir", type=str, default=str(settings.SEG_MODEL_PATH.parent / "figures"))
    args = parser.parse_args()

    if args.model_dir:
        md = Path(args.model_dir)
        model_path, config_path = md / "lesion_seg_model.pt", md / "lesion_seg_config.json"
    else:
        model_path, config_path = settings.SEG_MODEL_PATH, settings.SEG_CONFIG_PATH
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model, cfg = load_trained_model(model_path, config_path, device)
    if arch_from_config(cfg) != ARCH_ATTN_RESUNET or not getattr(model, "use_attention_gates", False):
        raise SystemExit("This model has no attention gates. Train with --arch attn_resunet (gates on) first.")

    size, threshold = int(cfg["image_size"]), float(cfg.get("threshold", settings.SEG_THRESHOLD))
    _, _, test_pairs = test_pairs_for_config(Path(args.dataset_path), cfg)
    rows = []
    for pair in test_pairs:
        with Image.open(pair.image_path) as im:
            rgb, pred, maps = attention_maps_for(model, im, size, device, threshold)
        gt = np.array(Image.fromarray(load_mask(pair.mask_path).astype(np.uint8) * 255)
                      .resize((size, size), Image.NEAREST)) > 0
        rows.append({"name": pair.name, "rgb": rgb, "gt": gt, "pred": pred, "maps": maps, "dice": _dice(pred, gt)})

    if args.pick == "worst":
        rows.sort(key=lambda r: r["dice"])
    elif args.pick == "best":
        rows.sort(key=lambda r: -r["dice"])
    elif args.pick == "random":
        rng = np.random.default_rng(0)
        rows = [rows[i] for i in rng.permutation(len(rows))]
    rows = rows[: max(1, args.n)]
    title = f"{cfg.get('encoder', '')} attention U-Net: test images ({args.pick})"
    for p in save_figure(rows, Path(args.out_dir), title):
        logger.info("Saved %s", p)


if __name__ == "__main__":
    main()
