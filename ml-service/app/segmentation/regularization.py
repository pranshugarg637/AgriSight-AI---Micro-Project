"""
Overfitting control for lesion-segmentation training.

The segmentation training set is small (a few hundred image/mask pairs), so
the training loop uses:

  * L2-style weight decay through AdamW ("decoupled weight decay"). Only
    conv / linear weights are decayed; BatchNorm parameters and biases are not,
    because shrinking them towards zero hurts normalisation without reducing
    overfitting.
  * an optional explicit L1 penalty  l1_lambda * sum(|w|)  over conv weights
    only, added to the loss (off by default; switched on in the ablation).
  * dropout inside the attention model (see attention_resunet.py).
  * gradient-norm clipping.
"""
from __future__ import annotations

import torch
import torch.nn as nn

_DECAY_MODULES = (nn.Conv2d, nn.ConvTranspose2d, nn.Linear)


def _decayed_weight_ids(model: nn.Module) -> set[int]:
    return {id(m.weight) for m in model.modules() if isinstance(m, _DECAY_MODULES) and m.weight is not None}


def optimizer_param_groups(model: nn.Module, weight_decay: float) -> list[dict]:
    """Two groups: conv/linear weights (decayed) and everything else (BN, biases: not decayed)."""
    decay_ids = _decayed_weight_ids(model)
    decay, no_decay = [], []
    for p in model.parameters():
        if not p.requires_grad:
            continue
        (decay if id(p) in decay_ids else no_decay).append(p)
    groups = []
    if decay:
        groups.append({"params": decay, "weight_decay": float(weight_decay), "name": "conv_linear_weights"})
    if no_decay:
        groups.append({"params": no_decay, "weight_decay": 0.0, "name": "bn_and_bias"})
    return groups


def conv_weights(model: nn.Module, trainable_only: bool = True) -> list[torch.Tensor]:
    out = []
    for m in model.modules():
        if isinstance(m, (nn.Conv2d, nn.ConvTranspose2d)) and m.weight is not None:
            if not trainable_only or m.weight.requires_grad:
                out.append(m.weight)
    return out


def l1_penalty(model: nn.Module, l1_lambda: float) -> torch.Tensor:
    """l1_lambda * sum(|w|) over trainable conv weights. Returns a 0 tensor when l1_lambda == 0."""
    params = list(model.parameters())
    device = params[0].device if params else torch.device("cpu")
    if l1_lambda <= 0:
        return torch.zeros((), device=device)
    weights = conv_weights(model)
    if not weights:
        return torch.zeros((), device=device)
    return l1_lambda * torch.stack([w.abs().sum() for w in weights]).sum()
