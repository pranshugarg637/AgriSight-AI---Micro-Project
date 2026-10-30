"""
Deep ensemble (RESEARCH). Train N independently initialised classifiers and use
their disagreement as an uncertainty signal.

    python -m app.research.ensemble --members 3          # trains models/ensemble/m0..m2 (hours on CPU)

Status: IMPLEMENTED; TRAINED only after you run it (CPU training of 3 members
takes several times the original training time). Members are saved separately
and never replace the production model.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

import numpy as np

from app.config import get_settings


def ensemble_uncertainty(member_probs: np.ndarray) -> dict:
    """member_probs: (M, K) or (M, N, K). Mean prediction, total entropy, mutual information (disagreement)."""
    p = np.clip(np.asarray(member_probs, dtype=np.float64), 1e-12, 1.0)
    mean = p.mean(axis=0)
    total = -(mean * np.log(mean)).sum(axis=-1)
    expected = -(p * np.log(p)).sum(axis=-1).mean(axis=0)
    return {"mean": mean, "entropy": total, "mutual_information": total - expected,
            "vote_agreement": (p.argmax(-1) == mean.argmax(-1)).mean(axis=0)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--members", type=int, default=3)
    ap.add_argument("extra", nargs="*", help="extra args passed to app.training.train")
    args = ap.parse_args(argv)
    base = get_settings().MODEL_PATH.parent / "ensemble"
    for i in range(args.members):
        d = base / f"m{i}"
        d.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "MODEL_PATH": str(d / "plant_disease_model.pt"), "MODEL_CONFIG_PATH": str(d / "model_config.json"),
               "CLASS_NAMES_PATH": str(d / "class_names.json"), "PYTHONHASHSEED": str(i)}
        print(f"Training ensemble member {i} -> {d}")
        rc = subprocess.call([sys.executable, "-m", "app.training.train", *args.extra], env=env)
        if rc:
            return rc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
