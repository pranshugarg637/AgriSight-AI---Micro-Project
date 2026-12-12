"""
Training loss for lesion segmentation: weighted BCE + soft Dice.

Why both: lesions are often a small share of the image. Plain BCE is
dominated by the many easy background pixels, so a model can score a low
BCE while missing small lesions. The soft-Dice term only looks at the
overlap of the lesion class, which pushes the model to actually find them.
BCE keeps training stable early on, when Dice gradients are noisy.
"""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F


def soft_dice_loss(logits: torch.Tensor, targets: torch.Tensor, smooth: float = 1.0) -> torch.Tensor:
    """1 - soft Dice, computed per image and averaged over the batch."""
    probs = torch.sigmoid(logits)
    dims = tuple(range(1, probs.ndim))
    intersection = (probs * targets).sum(dim=dims)
    denom = probs.sum(dim=dims) + targets.sum(dim=dims)
    dice = (2 * intersection + smooth) / (denom + smooth)
    return 1.0 - dice.mean()


class BCEDiceLoss(nn.Module):
    def __init__(self, bce_weight: float = 0.5, dice_weight: float = 0.5, smooth: float = 1.0):
        super().__init__()
        self.bce_weight = bce_weight
        self.dice_weight = dice_weight
        self.smooth = smooth

    def forward(self, logits: torch.Tensor, targets: torch.Tensor) -> torch.Tensor:
        bce = F.binary_cross_entropy_with_logits(logits, targets)
        dice = soft_dice_loss(logits, targets, self.smooth)
        return self.bce_weight * bce + self.dice_weight * dice


def focal_tversky_loss(logits: torch.Tensor, targets: torch.Tensor, alpha: float = 0.7, beta: float = 0.3,
                       gamma: float = 0.75, smooth: float = 1.0) -> torch.Tensor:
    """
    Focal Tversky loss (Abraham & Khan, 2019), averaged over the batch.

    Tversky index = TP / (TP + alpha*FN + beta*FP). With alpha > beta, missed
    lesion pixels (FN) cost more than extra ones (FP), which helps small lesions.
    The focal exponent gamma < 1 puts more weight on hard images.
    """
    probs = torch.sigmoid(logits)
    dims = tuple(range(1, probs.ndim))
    tp = (probs * targets).sum(dim=dims)
    fn = ((1 - probs) * targets).sum(dim=dims)
    fp = (probs * (1 - targets)).sum(dim=dims)
    tversky = (tp + smooth) / (tp + alpha * fn + beta * fp + smooth)
    return torch.pow((1.0 - tversky).clamp(min=0.0), gamma).mean()


class BCEFocalTverskyLoss(nn.Module):
    def __init__(self, bce_weight: float = 0.5, ft_weight: float = 0.5, alpha: float = 0.7, beta: float = 0.3,
                 gamma: float = 0.75):
        super().__init__()
        self.bce_weight, self.ft_weight = bce_weight, ft_weight
        self.alpha, self.beta, self.gamma = alpha, beta, gamma

    def forward(self, logits: torch.Tensor, targets: torch.Tensor) -> torch.Tensor:
        bce = F.binary_cross_entropy_with_logits(logits, targets)
        ft = focal_tversky_loss(logits, targets, self.alpha, self.beta, self.gamma)
        return self.bce_weight * bce + self.ft_weight * ft


LOSSES = {"bce_dice": BCEDiceLoss, "bce_focal_tversky": BCEFocalTverskyLoss}


def build_loss(name: str = "bce_dice") -> nn.Module:
    if name not in LOSSES:
        raise ValueError(f"Unknown loss {name!r}. Choose one of {sorted(LOSSES)}.")
    return LOSSES[name]()
