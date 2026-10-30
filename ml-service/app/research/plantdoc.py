"""
External (field-like) test set: PlantDoc -> the model's class names.

    python -m app.research.plantdoc --plantdoc ../data/PlantDoc/test --out ../data/plantdoc_mapped
    python -m app.training.run_evaluation --dataset-path ../data/plantdoc_mapped --full-dataset \\
        --report-id plantdoc-test --dataset-name "PlantDoc (matching classes)" --domain field --save-predictions

Only semantically matching classes are used (PlantDoc has classes PlantVillage
does not, e.g. "Tomato leaf yellow virus" maps, "Soyabean leaf" maps to healthy
only). The mapping below was written from PlantDoc's published class list --
CHECK it against your downloaded copy: the script prints every folder it could
not map and copies nothing for those. Near-duplicates of PlantVillage images
are reported (app.research.dedup) so leakage can be removed before reporting.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

MAPPING = {
    "Apple Scab Leaf": "Apple___Apple_scab",
    "Apple leaf": "Apple___healthy",
    "Apple rust leaf": "Apple___Cedar_apple_rust",
    "Bell_pepper leaf": "Pepper,_bell___healthy",
    "Bell_pepper leaf spot": "Pepper,_bell___Bacterial_spot",
    "Blueberry leaf": "Blueberry___healthy",
    "Cherry leaf": "Cherry_(including_sour)___healthy",
    "Corn Gray leaf spot": "Corn_(maize)___Cercospora_leaf_spot Gray_leaf_spot",
    "Corn leaf blight": "Corn_(maize)___Northern_Leaf_Blight",
    "Corn rust leaf": "Corn_(maize)___Common_rust_",
    "Peach leaf": "Peach___healthy",
    "Potato leaf early blight": "Potato___Early_blight",
    "Potato leaf late blight": "Potato___Late_blight",
    "Raspberry leaf": "Raspberry___healthy",
    "Soyabean leaf": "Soybean___healthy",
    "Squash Powdery mildew leaf": "Squash___Powdery_mildew",
    "Strawberry leaf": "Strawberry___healthy",
    "Tomato Early blight leaf": "Tomato___Early_blight",
    "Tomato Septoria leaf spot": "Tomato___Septoria_leaf_spot",
    "Tomato leaf": "Tomato___healthy",
    "Tomato leaf bacterial spot": "Tomato___Bacterial_spot",
    "Tomato leaf late blight": "Tomato___Late_blight",
    "Tomato leaf mosaic virus": "Tomato___Tomato_mosaic_virus",
    "Tomato leaf yellow virus": "Tomato___Tomato_Yellow_Leaf_Curl_Virus",
    "Tomato mold leaf": "Tomato___Leaf_Mold",
    "Tomato two spotted spider mites leaf": "Tomato___Spider_mites Two-spotted_spider_mite",
    "grape leaf": "Grape___healthy",
    "grape leaf black rot": "Grape___Black_rot",
}


def prepare(src: Path, out: Path, class_names: list[str], mapping: dict = MAPPING) -> dict:
    report = {"copied": {}, "unmapped_folders": [], "unknown_targets": []}
    for folder in sorted(p for p in src.iterdir() if p.is_dir()):
        target = mapping.get(folder.name)
        if target is None:
            report["unmapped_folders"].append(folder.name)
            continue
        if target not in class_names:
            report["unknown_targets"].append(target)
            continue
        dst = out / target
        dst.mkdir(parents=True, exist_ok=True)
        n = 0
        for f in folder.iterdir():
            if f.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
                shutil.copy2(f, dst / f"plantdoc_{f.name}")
                n += 1
        report["copied"][target] = report["copied"].get(target, 0) + n
    return report


def main(argv=None) -> int:
    from app.config import get_settings

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plantdoc", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    names = json.loads(get_settings().CLASS_NAMES_PATH.read_text(encoding="utf-8"))
    print(json.dumps(prepare(args.plantdoc, args.out, names), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
