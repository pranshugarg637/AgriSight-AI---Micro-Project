"""
Mixed infection / multi-label detection (RESEARCH). Status: BLOCKED until an
expert multi-label dataset exists (app.research.requirements["multilabel"]).

Architecture ready: the existing backbone with an independent sigmoid per
condition (BCE loss), evaluated with micro/macro F1, per-class precision/recall
and mAP. The existing U-Net provides lesion localisation; it does not tell
diseases apart.
"""
from __future__ import annotations

import torch.nn as nn


class MultiLabelHead(nn.Module):
    def __init__(self, in_features: int, num_conditions: int):
        super().__init__()
        self.fc = nn.Linear(in_features, num_conditions)

    def forward(self, features):
        return self.fc(features)  # use torch.sigmoid(...) >= threshold per condition


LOSS = nn.BCEWithLogitsLoss

if __name__ == "__main__":
    from app.research.requirements import require

    require("multilabel")
