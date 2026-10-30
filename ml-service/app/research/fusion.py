"""
AgriFusion-R: reliability-gated multimodal fusion (RESEARCH, not used in production).

Status: IMPLEMENTED (architecture + tests) / BLOCKED for training -- there is
no dataset yet where the same case has a leaf photo AND farmer-reported
symptoms AND weather AND crop stage AND history with a verified label. Training
on PlantVillage images with invented symptoms/weather would fabricate data, so
`app.research.train_fusion` refuses to run until data/multimodal/manifest.jsonl
contains real, verified records (docs/RESEARCH_METHODOLOGY.md).

Modalities (each optional; a missing modality is MASKED, never fed as zeros):
  image    pre-computed visual embedding (e.g. MobileNetV2 1280-d, DINOv2 384/768-d)
  symptom  binary/ternary answers to symptom questions (yes / no / unsure)
  weather  daily weather sequence (temperature, humidity, rain) -> GRU
  crop     crop id + growth stage id -> embeddings
  history  previous verified scans of the plot (class one-hot + severity) -> GRU

Fusion variants (compared in experiments):
  concat      concatenate available modality vectors (missing -> learned "absent" token)
  attention   attention over modality tokens (missing tokens masked out)
  gated       reliability-gated: gate_m = softmax_m( w(z_m, r_m) ) over AVAILABLE
              modalities only, where r_m are reliability features (input
              completeness, image quality, model uncertainty, measurement
              reliability, history verification). fused = sum_m gate_m * z_m.
The gate weights are returned so each prediction can show how much each
modality contributed.
"""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F

MODALITIES = ("image", "symptom", "weather", "crop", "history")


class FusionConfig:
    def __init__(self, num_classes: int, image_dim: int = 1280, n_symptoms: int = 16, weather_features: int = 3,
                 n_crops: int = 14, n_stages: int = 6, history_features: int = 40, hidden: int = 128,
                 reliability_features: int = 4, fusion: str = "gated", modality_dropout: float = 0.2):
        self.__dict__.update(locals())
        del self.__dict__["self"]


class AgriFusionR(nn.Module):
    def __init__(self, cfg: FusionConfig):
        super().__init__()
        h = cfg.hidden
        self.cfg = cfg
        self.enc = nn.ModuleDict({
            "image": nn.Sequential(nn.Linear(cfg.image_dim, h), nn.ReLU(), nn.Dropout(0.1)),
            "symptom": nn.Sequential(nn.Linear(cfg.n_symptoms * 3, h), nn.ReLU()),
            "crop": nn.Identity(),
        })
        self.crop_emb = nn.Embedding(cfg.n_crops, h // 2)
        self.stage_emb = nn.Embedding(cfg.n_stages, h // 2)
        self.weather_gru = nn.GRU(cfg.weather_features, h, batch_first=True)
        self.history_gru = nn.GRU(cfg.history_features, h, batch_first=True)
        self.absent = nn.Parameter(torch.zeros(len(MODALITIES), h))
        self.gate = nn.Sequential(nn.Linear(h + cfg.reliability_features, h // 2), nn.ReLU(), nn.Linear(h // 2, 1))
        self.attn_q = nn.Parameter(torch.randn(h) / h ** 0.5)
        self.head = nn.Sequential(nn.Linear(h * (len(MODALITIES) if cfg.fusion == "concat" else 1), h), nn.ReLU(), nn.Linear(h, cfg.num_classes))

    def encode(self, batch: dict) -> torch.Tensor:
        """-> (B, M, h) modality vectors (absent ones replaced by a learned token)."""
        b = batch["mask"].shape[0]
        h = self.cfg.hidden
        z = torch.zeros(b, len(MODALITIES), h, device=batch["mask"].device)
        if "image" in batch:
            z[:, 0] = self.enc["image"](batch["image"])
        if "symptom" in batch:
            z[:, 1] = self.enc["symptom"](F.one_hot(batch["symptom"].long().clamp(0, 2), 3).flatten(1).float())
        if "weather" in batch:
            z[:, 2] = self.weather_gru(batch["weather"])[1][-1]
        if "crop" in batch:
            z[:, 3] = torch.cat([self.crop_emb(batch["crop"][:, 0].long()), self.stage_emb(batch["crop"][:, 1].long())], dim=1)
        if "history" in batch:
            z[:, 4] = self.history_gru(batch["history"])[1][-1]
        mask = batch["mask"].bool()
        return torch.where(mask.unsqueeze(-1), z, self.absent.unsqueeze(0).expand(b, -1, -1))

    def forward(self, batch: dict) -> tuple[torch.Tensor, torch.Tensor]:
        """Returns (logits, modality_weights (B, M))."""
        mask = batch["mask"].bool()
        if self.training and self.cfg.modality_dropout > 0:
            drop = torch.rand_like(mask, dtype=torch.float) < self.cfg.modality_dropout
            keep_one = drop.all(dim=1, keepdim=True) & mask  # never drop every available modality
            mask = mask & ~(drop & ~keep_one)
            batch = {**batch, "mask": mask}
        z = self.encode(batch)
        if self.cfg.fusion == "concat":
            weights = mask.float() / mask.float().sum(1, keepdim=True).clamp(min=1)
            return self.head(z.flatten(1)), weights
        if self.cfg.fusion == "attention":
            scores = (z @ self.attn_q) / z.shape[-1] ** 0.5
        else:  # reliability-gated
            rel = batch.get("reliability")
            if rel is None:
                rel = torch.ones(z.shape[0], z.shape[1], self.cfg.reliability_features, device=z.device)
            scores = self.gate(torch.cat([z, rel], dim=-1)).squeeze(-1)
        scores = scores.masked_fill(~mask, float("-inf"))
        weights = torch.softmax(scores, dim=1)
        fused = (weights.unsqueeze(-1) * z).sum(1)
        return self.head(fused), weights
