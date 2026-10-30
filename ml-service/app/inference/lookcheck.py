"""
Look-Check: was the model looking at the right place?

A CNN can be confident while its evidence is a shadow, a mesh or the
background (this project's own Grad-CAM audit found such a case). Look-Check
measures, for every prediction, how much of the Grad-CAM heat falls

  * on the leaf      (leaf mask from the colour/saturation rule already used for
                      severity -- app.segmentation.inference.estimate_leaf_mask)
  * on the lesions   (U-Net lesion mask, only for non-healthy HIGH results when
                      the segmentation model is available)

and, ONLY when thresholds have been fitted on the validation split
(python -m app.calibration.fit_all), downgrades the result one tier
(high -> low, low -> unreliable) with a plain-language reason. Without fitted
thresholds the ratios are reported but nothing is changed.

Limitations: the leaf mask is a colour rule and fails on busy backgrounds;
Grad-CAM is coarse (7x7 for MobileNetV2, upsampled); a high on-leaf ratio does
not prove the model is right. Whether Look-Check actually improves selective
accuracy must be measured (risk-coverage / AURC in the reliability report).
"""
from __future__ import annotations

import numpy as np
from PIL import Image

LOOK_MESSAGES = {
    "attention_off_leaf": "The system was not looking at the leaf. Please take a closer photo of one leaf, filling the frame.",
    "attention_off_lesion": "The system was not looking at the diseased spots. Please take a closer, sharper photo of the affected area.",
}


def leaf_mask_for(image: Image.Image, size: int) -> np.ndarray:
    from app.segmentation.inference import estimate_leaf_mask

    rgb = np.array(image.convert("RGB").resize((size, size), Image.BILINEAR))
    return estimate_leaf_mask(rgb)


def on_target_ratio(heatmap: np.ndarray, mask: np.ndarray) -> float | None:
    heat = np.asarray(heatmap, dtype=np.float64)
    m = np.asarray(mask, dtype=bool)
    if m.shape != heat.shape:
        m = np.array(Image.fromarray(m.astype(np.uint8) * 255).resize(heat.shape[::-1], Image.NEAREST)) > 127
    total = heat.sum()
    if total <= 1e-9:
        return None
    return float((heat * m).sum() / total)


def look_check(heatmap: np.ndarray, image: Image.Image, cfg: dict | None) -> dict:
    """Leaf part (always measured). cfg = model_config['look_check'] or None."""
    size = heatmap.shape[0]
    ratio = on_target_ratio(heatmap, leaf_mask_for(image, size))
    thr = (cfg or {}).get("on_leaf_threshold")
    out = {
        "on_leaf_ratio": ratio,
        "on_lesion_ratio": None,
        "fitted": thr is not None,
        "on_leaf_threshold": thr,
        "on_lesion_threshold": (cfg or {}).get("on_lesion_threshold"),
        "downgraded": False,
        "reason": None,
    }
    if thr is not None and ratio is not None and ratio < thr:
        out["downgraded"] = True
        out["reason"] = "attention_off_leaf"
    return out


def add_lesion_check(result: dict, heatmap: np.ndarray, lesion_mask: np.ndarray | None) -> dict:
    if result is None or lesion_mask is None or heatmap is None:
        return result
    ratio = on_target_ratio(heatmap, lesion_mask)
    result["on_lesion_ratio"] = ratio
    thr = result.get("on_lesion_threshold")
    if thr is not None and ratio is not None and ratio < thr and not result.get("downgraded"):
        result["downgraded"] = True
        result["reason"] = "attention_off_lesion"
    return result


def downgrade(diagnosis, reason: str) -> None:
    """One tier down: high -> low, low -> unreliable. Never upgrades."""
    if diagnosis.confidence_level == "high":
        diagnosis.confidence_level = "low"
        diagnosis.is_reliable = False
        diagnosis.message = f"Low-confidence prediction. {LOOK_MESSAGES[reason]}"
    elif diagnosis.confidence_level == "low":
        diagnosis.confidence_level = "unreliable"
        diagnosis.is_reliable = False
        diagnosis.unreliable_reason = reason
        diagnosis.message = LOOK_MESSAGES[reason]
