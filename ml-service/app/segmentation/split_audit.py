"""
Split integrity for the segmentation dataset.

1. Duplicate audit: exact duplicates (same SHA-256 of the file bytes) and
   near-duplicates (32x32 grey thumbnails whose mean absolute difference is
   <= `near_threshold` grey levels, i.e. the same photo re-saved, resized or
   re-compressed) are grouped, so a picture and its near-copy can never land
   in different splits (that would leak test images into training).
   A coarse 8x8 hash is deliberately NOT used: on leaves photographed on plain
   backgrounds it groups different leaves that merely look alike.
   Flipped/rotated copies are not detected.
2. Grouped, seeded split: groups (not single images) are shuffled and cut into
   train / val / test. When every group is a single image this gives exactly
   the same split as `dataset.split_pairs`.
3. Split manifest: the exact file names in each split, saved to
   models/seg_split_manifest.json, so every later run (the attention model,
   the baseline, the ablation, evaluate.py, visualize.py) uses the same images.
"""
from __future__ import annotations

import hashlib
import json
import logging
import random
import time
from pathlib import Path

import numpy as np
from PIL import Image

from app.segmentation.dataset import SegmentationDatasetError, SegPair

logger = logging.getLogger(__name__)

MANIFEST_NAME = "seg_split_manifest.json"
AUDIT_NAME = "seg_dataset_audit.json"
DEFAULT_NEAR_THRESHOLD = 1.0  # mean |difference| in grey levels (0-255) of 32x32 thumbnails
THUMB_SIZE = 32


# --- Hashing -------------------------------------------------------------------------

def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def grey_thumbnail(path: Path, size: int = THUMB_SIZE) -> np.ndarray:
    """size x size grey thumbnail as float32 (0-255). Area resampling averages away JPEG noise."""
    with Image.open(path) as im:
        return np.asarray(im.convert("L").resize((size, size), Image.BOX), dtype=np.float32)


class _UnionFind:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def find_duplicate_groups(pairs: list[SegPair], near_threshold: float = DEFAULT_NEAR_THRESHOLD,
                          ) -> tuple[list[list[str]], dict]:
    """
    Returns (groups, audit). `groups` covers every pair name exactly once
    (singletons included), each group sorted, groups sorted by first name.
    near_threshold < 0 switches the near-duplicate check off (exact only).
    """
    ordered = sorted(pairs, key=lambda p: p.name)
    n = len(ordered)
    uf = _UnionFind(n)
    sha = [file_sha256(p.image_path) for p in ordered]
    exact_links = []
    first_by_sha: dict[str, int] = {}
    for i, h in enumerate(sha):
        if h in first_by_sha:
            uf.union(first_by_sha[h], i)
            exact_links.append((ordered[first_by_sha[h]].name, ordered[i].name))
        else:
            first_by_sha[h] = i

    near_links = []
    if near_threshold >= 0 and n > 1:
        thumbs = np.stack([grey_thumbnail(p.image_path).ravel() for p in ordered])
        for i in range(n - 1):
            dist = np.abs(thumbs[i + 1:] - thumbs[i]).mean(axis=1)
            for k in np.nonzero(dist <= near_threshold)[0]:
                j = i + 1 + int(k)
                if sha[i] != sha[j]:
                    near_links.append((ordered[i].name, ordered[j].name, round(float(dist[k]), 3)))
                uf.union(i, j)

    by_root: dict[int, list[str]] = {}
    for i, p in enumerate(ordered):
        by_root.setdefault(uf.find(i), []).append(p.name)
    groups = sorted((sorted(g) for g in by_root.values()), key=lambda g: g[0])
    multi = [g for g in groups if len(g) > 1]
    largest = max((len(g) for g in groups), default=0)
    audit = {
        "n_images": n,
        "near_duplicate_method": (f"mean absolute grey-level difference of {THUMB_SIZE}x{THUMB_SIZE} thumbnails"
                                  if near_threshold >= 0 else "off"),
        "near_threshold_grey_levels": near_threshold,
        "n_exact_duplicate_links": len(exact_links),
        "n_near_duplicate_links": len(near_links),
        "n_groups": len(groups),
        "n_groups_with_more_than_one_image": len(multi),
        "n_images_in_such_groups": sum(len(g) for g in multi),
        "largest_group_size": largest,
        "exact_duplicates": exact_links,
        "near_duplicates": near_links[:500],
        "groups_with_more_than_one_image": multi[:200],
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    if n and largest > max(5, 0.05 * n):
        logger.warning("Largest duplicate group has %d images (%.0f%% of the data). Check %s; if these are "
                       "different photos, lower --near-threshold.", largest, 100 * largest / n, AUDIT_NAME)
    return groups, audit


# --- Grouped split -------------------------------------------------------------------

def split_pairs_grouped(pairs: list[SegPair], val_split: float, test_split: float, seed: int = 42,
                        groups: list[list[str]] | None = None):
    """
    Seeded train/val/test split that never separates a duplicate group.
    With no groups (or only singletons) the result equals dataset.split_pairs.
    """
    by_name = {p.name: p for p in pairs}
    if groups is None:
        groups = [[name] for name in sorted(by_name)]
    ordered_groups = sorted((sorted(g) for g in groups), key=lambda g: g[0])
    rng = random.Random(seed)
    rng.shuffle(ordered_groups)

    n = len(by_name)
    n_val, n_test = int(n * val_split), int(n * test_split)
    if n >= 3:
        n_val, n_test = max(1, n_val), max(1, n_test)
    n_train = n - n_val - n_test
    if n_train < 1:
        raise SegmentationDatasetError(f"Not enough pairs ({n}) for a train/val/test split.")

    # Fill train first, then val, then test (same order as split_pairs, so singletons give the
    # identical split). A group that does not fit goes to the split with the most room left.
    targets = {"train": n_train, "val": n_val, "test": n - n_train - n_val}
    parts: dict[str, list[SegPair]] = {"train": [], "val": [], "test": []}
    for g in ordered_groups:
        items = [by_name[name] for name in g]
        for key in ("train", "val", "test"):
            if len(parts[key]) + len(items) <= targets[key]:
                parts[key].extend(items)
                break
        else:
            key = max(parts, key=lambda k: targets[k] - len(parts[k]))
            parts[key].extend(items)
    train, val, test = parts["train"], parts["val"], parts["test"]
    if not val or not test:
        raise SegmentationDatasetError("Duplicate groups are too large to leave a validation and a test split.")
    return train, val, test


# --- Manifest ------------------------------------------------------------------------

def build_manifest(train, val, test, *, seed: int, val_split: float, test_split: float, dataset_path: Path,
                   dedup: bool, near_threshold: float) -> dict:
    return {
        "dataset_path": str(dataset_path),
        "seed": seed,
        "val_split": val_split,
        "test_split": test_split,
        "dedup_grouping": dedup,
        "near_threshold_grey_levels": near_threshold if dedup else None,
        "sizes": {"train": len(train), "val": len(val), "test": len(test)},
        "train": sorted(p.name for p in train),
        "val": sorted(p.name for p in val),
        "test": sorted(p.name for p in test),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def same_split(a: dict, b: dict) -> bool:
    return all(sorted(a.get(k, [])) == sorted(b.get(k, [])) for k in ("train", "val", "test"))


def save_json(obj: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=2)


def load_manifest(path: Path) -> dict | None:
    path = Path(path)
    if not path.exists():
        return None
    with open(path) as f:
        return json.load(f)


def pairs_from_manifest(pairs: list[SegPair], manifest: dict):
    by_name = {p.name: p for p in pairs}
    missing = [n for k in ("train", "val", "test") for n in manifest[k] if n not in by_name]
    if missing:
        raise SegmentationDatasetError(
            f"{len(missing)} images in the split manifest are missing from the dataset (e.g. {missing[:3]}). "
            "Restore them or re-split with --overwrite-split."
        )
    return tuple([by_name[n] for n in manifest[k]] for k in ("train", "val", "test"))


def resolve_split(pairs: list[SegPair], *, dataset_path: Path, val_split: float, test_split: float, seed: int,
                  manifest_path: Path, audit_path: Path | None = None, dedup: bool = True,
                  near_threshold: float = DEFAULT_NEAR_THRESHOLD, overwrite_split: bool = False):
    """
    Returns (train, val, test, manifest). Reuses an existing manifest when it
    matches; refuses to silently change the split unless overwrite_split=True.
    """
    manifest_path = Path(manifest_path)
    audit_path = Path(audit_path) if audit_path else manifest_path.parent / AUDIT_NAME
    groups = None
    if dedup:
        groups, audit = find_duplicate_groups(pairs, near_threshold)
        save_json(audit, audit_path)
        logger.info("Duplicate audit: %d exact + %d near-duplicate links, %d groups with >1 image.",
                    audit["n_exact_duplicate_links"], audit["n_near_duplicate_links"],
                    audit["n_groups_with_more_than_one_image"])
    train, val, test = split_pairs_grouped(pairs, val_split, test_split, seed, groups)
    manifest = build_manifest(train, val, test, seed=seed, val_split=val_split, test_split=test_split,
                              dataset_path=dataset_path, dedup=dedup, near_threshold=near_threshold)

    existing = load_manifest(manifest_path)
    if existing is not None and not overwrite_split:
        if not same_split(existing, manifest):
            raise SegmentationDatasetError(
                f"A different split is already saved in {manifest_path} (seed {existing.get('seed')}, "
                f"val {existing.get('val_split')}, test {existing.get('test_split')}). Comparisons are only fair "
                "on the same test images. Use the same settings, or pass --overwrite-split to replace it "
                "(then retrain every model you want to compare)."
            )
        return train, val, test, existing
    save_json(manifest, manifest_path)
    return train, val, test, manifest
