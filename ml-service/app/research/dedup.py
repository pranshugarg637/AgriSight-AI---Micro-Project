"""
Near-duplicate image detection (difference hash) to prevent data leakage:
the same leaf photographed twice must not end up in both training and test, and
a field test set must not contain copies of PlantVillage images.

    python -m app.research.dedup ../data/field_test            # report near-duplicates
    python -m app.research.dedup ../data/field_test --against ../data/plantvillage
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

EXT = {".jpg", ".jpeg", ".png", ".webp"}


def dhash(image: Image.Image, size: int = 8) -> int:
    g = np.asarray(image.convert("L").resize((size + 1, size), Image.BILINEAR), dtype=np.int16)
    bits = (g[:, 1:] > g[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def hash_folder(folder: Path) -> dict[str, int]:
    out = {}
    for p in sorted(folder.rglob("*")):
        if p.suffix.lower() in EXT:
            try:
                out[str(p.relative_to(folder))] = dhash(Image.open(p))
            except Exception:
                continue
    return out


def near_duplicates(hashes: dict[str, int], max_distance: int = 4, others: dict[str, int] | None = None) -> list[tuple[str, str, int]]:
    items = list(hashes.items())
    pairs = []
    if others is None:
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                d = hamming(items[i][1], items[j][1])
                if d <= max_distance:
                    pairs.append((items[i][0], items[j][0], d))
    else:
        for a, ha in items:
            for b, hb in others.items():
                d = hamming(ha, hb)
                if d <= max_distance:
                    pairs.append((a, b, d))
    return pairs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--against", type=Path, default=None)
    ap.add_argument("--max-distance", type=int, default=4)
    args = ap.parse_args(argv)
    h = hash_folder(args.folder)
    others = hash_folder(args.against) if args.against else None
    pairs = near_duplicates(h, args.max_distance, others)
    print(json.dumps({"images": len(h), "near_duplicate_pairs": len(pairs), "pairs": pairs[:200]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
