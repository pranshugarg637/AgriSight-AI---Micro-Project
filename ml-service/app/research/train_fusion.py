"""
Train / compare AgriFusion-R fusion variants (concat vs attention vs reliability-gated).

    python -m app.research.train_fusion

Refuses to run (BLOCKED) until data/multimodal/manifest.jsonl holds enough REAL,
expert-verified multimodal records -- see app/research/requirements.py.
"""
from __future__ import annotations

from app.research.requirements import require


def main() -> int:
    require("multimodal")
    raise SystemExit("Data is present: implement the loader for your manifest format in app/research/train_fusion.py "
                     "(the model is app.research.fusion.AgriFusionR; compare fusion='concat'|'attention'|'gated').")


if __name__ == "__main__":
    raise SystemExit(main())
