"""
Source authority tiers and diagnosis matching for retrieved evidence.

Tier 1  Indian authorities: ICAR institutes and KVKs, Indian state agricultural
        universities, central/state agriculture departments, CIB&RC-approved
        labels (domains .gov.in / .nic.in / .ac.in / .res.in / icar.org.in, or
        an explicit "tier": 1 in the document's .meta.json).
Tier 2  Foreign university extension services and FAO (shown to farmers with
        "may differ for Indian conditions").
Tier 3  Anything else / unknown / placeholder: may be shown as a source, but
        never counts as support for a disease-specific recommendation.

A disease-specific recommendation needs STRONG evidence: at least one Tier-1
chunk, or Tier-2 chunks from at least TRUST_MIN_TIER2_SOURCES independent
publishers (two guides from the same university count as one).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

TIER1_DOMAINS = (".gov.in", ".nic.in", ".ac.in", ".res.in", "icar.org.in", "icar.gov.in")
TIER1_WORDS = (
    "icar",
    "indian council of agricultural research",
    "krishi vigyan kendra",
    "kvk",
    "government of india",
    "ministry of agriculture",
    "department of agriculture",
    "directorate of plant protection",
    "central insecticides board",
    "cib&rc",
    "iari",
    "tnau",
    "pau ",
    "punjab agricultural university",
    "tamil nadu agricultural university",
    "ranga agricultural university",
    "krishi vishwavidyalaya",
    "krishi viswavidyalaya",
    "agricultural university, ",
)
TIER2_WORDS = ("university", "extension", "fao", "food and agriculture organization", "cooperative extension")
PLACEHOLDER_WORDS = ("placeholder", "sample", "example", "illustrative")


@dataclass
class SourceInfo:
    tier: int  # 1, 2 or 3
    label: str  # "indian_authority" | "foreign_extension" | "unrated"
    reason: str


def classify_source(organization: str = "", title: str = "", source_url: str = "", explicit_tier: int | None = None) -> SourceInfo:
    org = f" {organization or ''} ".lower()
    text = f"{org} {(title or '').lower()}"
    url = (source_url or "").lower()
    if any(w in text for w in PLACEHOLDER_WORDS):
        return SourceInfo(3, "unrated", "placeholder document")
    if explicit_tier in (1, 2, 3):
        return SourceInfo(explicit_tier, {1: "indian_authority", 2: "foreign_extension", 3: "unrated"}[explicit_tier], "set in .meta.json")
    host = re.sub(r"^https?://", "", url).split("/")[0]
    if any(host.endswith(d) or d in host for d in TIER1_DOMAINS):
        return SourceInfo(1, "indian_authority", f"official Indian domain ({host})")
    if any(w in text for w in TIER1_WORDS):
        return SourceInfo(1, "indian_authority", "Indian agricultural authority")
    if host.endswith(".edu") or any(w in text for w in TIER2_WORDS):
        return SourceInfo(2, "foreign_extension", "university / extension publication")
    return SourceInfo(3, "unrated", "unknown publisher")


def chunk_source(chunk) -> SourceInfo:
    return classify_source(
        getattr(chunk, "organization", ""),
        getattr(chunk, "title", ""),
        getattr(chunk, "source_url", ""),
        getattr(chunk, "tier", None),
    )


_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"leaf", "leaves", "spot", "the", "of", "and", "a", "two", "spotted", "including", "sour", "bell"}
CROP_ALIASES = {
    "corn (maize)": ("corn", "maize"),
    "pepper, bell": ("pepper", "capsicum", "chilli"),
    "pepper bell": ("pepper", "capsicum"),
    "cherry (including sour)": ("cherry",),
    "orange": ("orange", "citrus"),
}


def _norm(s: str) -> str:
    return " ".join(_WORD.findall((s or "").lower().replace("_", " ")))


def _disease_variants(disease: str) -> list[str]:
    """'Cercospora leaf spot Gray leaf spot' -> ['cercospora leaf spot gray leaf spot', 'cercospora', 'gray leaf spot']."""
    d = _norm(disease)
    out = [d]
    raw = (disease or "").replace("_", " ")
    for part in re.split(r"\(|\)|/|,|\bgray\b|\bgrey\b", raw, flags=re.I):
        p = _norm(part)
        if p and p != d and len(p) > 3:
            out.append(p)
    if "gray leaf spot" in d or "grey leaf spot" in d:
        out += ["gray leaf spot", "grey leaf spot"]
    if "haunglongbing" in d or "huanglongbing" in d or "citrus greening" in d:
        out += ["huanglongbing", "citrus greening", "hlb"]
    if "esca" in d:
        out += ["esca", "black measles"]
    if "isariopsis" in d:
        out += ["isariopsis", "leaf blight"]
    if "spider mites" in d:
        out += ["spider mite", "two spotted spider mite"]
    if "yellow leaf curl" in d:
        out += ["yellow leaf curl", "tylcv"]
    return list(dict.fromkeys(v for v in out if v))


def _crop_variants(crop: str) -> list[str]:
    c = (crop or "").strip().lower()
    for key, alias in CROP_ALIASES.items():
        if c == key or c.startswith(key.split(" ")[0]):
            return list(alias)
    return [_norm(crop).split(" ")[0]] if crop else []


def _contains_phrase(haystack: str, phrase: str) -> bool:
    if not phrase:
        return False
    words = [w for w in phrase.split() if w not in _STOP] or phrase.split()
    hay = f" {haystack} "
    if f" {phrase} " in hay:
        return True
    # all significant words present (handles "late blight of tomato")
    return all(f" {w} " in hay or f" {w}s " in hay for w in words)


def chunk_matches(chunk, crop: str, disease: str) -> bool:
    """Does this chunk talk about this crop AND this disease?"""
    meta_crop = _norm(getattr(chunk, "crop", ""))
    meta_dis = _norm(getattr(chunk, "disease", ""))
    head = _norm(f"{getattr(chunk, 'title', '')} {getattr(chunk, 'filename', '')}")
    body = _norm(getattr(chunk, "text", ""))
    crops = _crop_variants(crop)
    diseases = _disease_variants(disease)

    def crop_ok(text):
        return any(_contains_phrase(text, c) for c in crops)

    def dis_ok(text):
        return any(_contains_phrase(text, d) for d in diseases)

    if meta_crop not in ("", "general") and meta_dis not in ("", "general"):
        return crop_ok(meta_crop) and dis_ok(meta_dis)
    # Unlabelled chunk: decide from title/file name and the chunk text itself.
    return (crop_ok(head) or crop_ok(body)) and (dis_ok(head) or dis_ok(body))


@dataclass
class EvidenceAssessment:
    chunks: list
    strength: str  # "strong" | "weak" | "none"
    tier_counts: dict
    independent_tier2: int
    filtered_out: int


def assess_evidence(chunks: list, targets: list[tuple[str, str]], min_tier2: int = 2) -> EvidenceAssessment:
    """Keep chunks matching any (crop, disease) target and rate the support."""
    kept = [c for c in chunks if any(chunk_matches(c, crop, dis) for crop, dis in targets)]
    tiers = {1: 0, 2: 0, 3: 0}
    tier2_publishers = set()
    for c in kept:
        info = chunk_source(c)
        tiers[info.tier] += 1
        if info.tier == 2:
            # Independent = a different publisher (two guides from one university count once).
            tier2_publishers.add((getattr(c, "organization", "") or getattr(c, "filename", "")).strip().lower())
    independent = len(tier2_publishers)
    if tiers[1] >= 1 or independent >= min_tier2:
        strength = "strong"
    elif kept:
        strength = "weak"
    else:
        strength = "none"
    return EvidenceAssessment(kept, strength, tiers, independent, len(chunks) - len(kept))
