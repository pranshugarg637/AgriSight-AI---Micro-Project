#!/usr/bin/env python3
"""
Hindi review sheet: every Hindi string next to its English original, in one CSV
a native speaker can fix in Excel / Google Sheets, then import back.

    python scripts/hindi_review.py export                 # -> data/hindi_review.csv
    python scripts/hindi_review.py import data/hindi_review.csv --reviewer "Name"

Covers: app text (frontend/src/i18n/locales/{en,hi}.json), voice scripts
(audio_scripts/{en,hi}/*.json -> clips) and symptom questions
(knowledge_base/questions/*.json -> text.en / text.hi).
Columns: source, file, key, english, hindi, corrected_hindi, note.
Only rows with a non-empty corrected_hindi are changed on import. Voice-script
files whose clips were all reviewed are marked reviewed_by_native_speaker=true
(regenerate the audio afterwards: python scripts/generate_audio.py).
Uses only the Python standard library.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCALES = ROOT / "frontend" / "src" / "i18n" / "locales"
AUDIO = ROOT / "audio_scripts"
QUESTIONS = ROOT / "knowledge_base" / "questions"
DEFAULT_CSV = ROOT / "data" / "hindi_review.csv"
FIELDS = ["source", "file", "key", "english", "hindi", "corrected_hindi", "note"]


def flat(d, prefix=""):
    for k, v in d.items():
        if k == "_meta":
            continue
        if isinstance(v, dict):
            yield from flat(v, f"{prefix}{k}.")
        else:
            yield f"{prefix}{k}", v


def rows():
    en = dict(flat(json.loads((LOCALES / "en.json").read_text(encoding="utf-8"))))
    hi = dict(flat(json.loads((LOCALES / "hi.json").read_text(encoding="utf-8"))))
    for k, v in en.items():
        yield {"source": "app", "file": "frontend/src/i18n/locales/hi.json", "key": k, "english": v, "hindi": hi.get(k, ""),
               "note": "" if k in hi else "missing in Hindi (shows English)"}
    for hf in sorted((AUDIO / "hi").glob("*.json")):
        hdoc = json.loads(hf.read_text(encoding="utf-8"))
        ef = AUDIO / "en" / hf.name
        edoc = json.loads(ef.read_text(encoding="utf-8")) if ef.exists() else {}
        for k, v in (hdoc.get("clips") or {}).items():
            yield {"source": "voice", "file": f"audio_scripts/hi/{hf.name}", "key": f"clips.{k}",
                   "english": (edoc.get("clips") or {}).get(k, ""), "hindi": v, "note": ""}
    for qf in sorted(QUESTIONS.glob("*.json")):
        q = json.loads(qf.read_text(encoding="utf-8"))
        for item in q.get("questions", []):
            t = item.get("text") or {}
            yield {"source": "question", "file": f"knowledge_base/questions/{qf.name}", "key": f"{item.get('id')}.text",
                   "english": t.get("en", ""), "hindi": t.get("hi", ""), "note": ""}


def export(path: Path = DEFAULT_CSV) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = list(rows())
    with path.open("w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig so Excel shows Devanagari
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in data:
            w.writerow({**r, "corrected_hindi": ""})
    print(f"Wrote {len(data)} rows to {path}")
    return 0


def _set_nested(d: dict, dotted: str, value: str) -> None:
    keys = dotted.split(".")
    for k in keys[:-1]:
        d = d.setdefault(k, {})
    d[keys[-1]] = value


def do_import(path: Path, reviewer: str) -> int:
    changes = [r for r in csv.DictReader(path.open(encoding="utf-8-sig")) if (r.get("corrected_hindi") or "").strip()]
    by_file: dict[str, list[dict]] = {}
    for r in changes:
        by_file.setdefault(r["file"], []).append(r)
    for rel, items in by_file.items():
        p = ROOT / rel
        doc = json.loads(p.read_text(encoding="utf-8"))
        for r in items:
            new = r["corrected_hindi"].strip()
            if r["source"] == "app" or r["source"] == "voice":
                _set_nested(doc, r["key"], new)
            elif r["source"] == "question":
                qid = r["key"].split(".")[0]
                for q in doc.get("questions", []):
                    if q.get("id") == qid:
                        q.setdefault("text", {})["hi"] = new
        if r["source"] in ("voice", "question"):
            doc["reviewed_by_native_speaker"] = True
            doc["reviewed_by"] = reviewer
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Updated {len(items)} string(s) in {rel}")
    print(f"{len(changes)} correction(s) imported. Re-generate voice clips if voice scripts changed.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "export":
        raise SystemExit(export(Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_CSV))
    if len(sys.argv) >= 3 and sys.argv[1] == "import":
        reviewer = sys.argv[sys.argv.index("--reviewer") + 1] if "--reviewer" in sys.argv else "unknown"
        raise SystemExit(do_import(Path(sys.argv[2]), reviewer))
    print(__doc__)
    raise SystemExit(2)
