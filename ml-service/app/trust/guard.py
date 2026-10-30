"""
Sentence-level guards applied to every generated answer before a farmer sees
it. They catch the most harmful kind of hallucination in agricultural advice:
invented numbers (doses, intervals, percentages) and invented chemicals.

* Numbers: every number in a checked sentence must appear in the evidence it
  cites (or, without citations, in some retrieved chunk).
* Chemicals / products: every pesticide-like name must appear in that
  evidence. When the diagnosis is ambiguous or the evidence is weak, chemical
  names are not allowed at all (only shared, non-chemical steps).

The chemical list is deliberately broad (active ingredients commonly sold in
India plus suffix patterns such as -azole, -strobin, -carb). It is a safety net
on top of the NLI check, not a registry of approved products.
"""
from __future__ import annotations

import re

CHEMICAL_NAMES = {
    "mancozeb", "chlorothalonil", "copper oxychloride", "copper hydroxide", "copper sulphate", "copper sulfate", "bordeaux",
    "metalaxyl", "mefenoxam", "cymoxanil", "dimethomorph", "fosetyl", "propamocarb", "azoxystrobin", "pyraclostrobin",
    "trifloxystrobin", "kresoxim", "carbendazim", "thiophanate", "benomyl", "propiconazole", "tebuconazole", "hexaconazole",
    "difenoconazole", "myclobutanil", "triadimefon", "captan", "zineb", "ziram", "thiram", "sulphur", "sulfur", "wettable sulphur",
    "streptomycin", "streptocycline", "kasugamycin", "validamycin", "iprodione", "fluopicolide", "famoxadone", "fenamidone",
    "imidacloprid", "thiamethoxam", "acetamiprid", "dimethoate", "chlorpyrifos", "cypermethrin", "deltamethrin", "lambda-cyhalothrin",
    "malathion", "profenofos", "quinalphos", "spinosad", "emamectin", "abamectin", "fipronil", "neem oil", "azadirachtin",
    "glyphosate", "paraquat", "2,4-d", "atrazine", "carbofuran", "phorate", "monocrotophos", "acephate", "dicofol", "propargite",
    "fenpyroximate", "hexythiazox", "spiromesifen", "diafenthiuron", "fungicide", "insecticide", "pesticide", "miticide", "bactericide",
}
# Generic class words are allowed when the evidence uses them too, but on their own they are not "a chemical name".
GENERIC_CLASS_WORDS = {"fungicide", "insecticide", "pesticide", "miticide", "bactericide"}
CHEMICAL_SUFFIX = re.compile(r"\b[a-z]{4,}(?:azole|strobin|conazole|carb|thion|phos|cypermethrin|mectin|cycline|amide)\b", re.I)

_NUMBER = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?)(?:\s*(%|percent|ml|l|litre|liter|g|gm|kg|ppm|days?|hours?|hrs?|weeks?|°\s*[cf]|degrees?|cm|mm|m|acres?|ha|hectares?))?", re.I)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower())


def numbers_in(text: str) -> list[str]:
    return [m.group(1).replace(",", ".") for m in _NUMBER.finditer(text or "")]


def chemicals_in(text: str) -> list[str]:
    t = _norm(text)
    found = {c for c in CHEMICAL_NAMES if re.search(rf"(?<![a-z]){re.escape(c)}(?![a-z])", t)}
    found |= {m.group(0).lower() for m in CHEMICAL_SUFFIX.finditer(t)}
    return sorted(found)


def specific_chemicals_in(text: str) -> list[str]:
    return [c for c in chemicals_in(text) if c not in GENERIC_CLASS_WORDS]


def check_sentence(sentence: str, evidence_texts: list[str], allow_chemicals: bool = True) -> str | None:
    """None if the sentence may stay, otherwise the reason it must be removed."""
    ev = _norm(" ".join(evidence_texts))
    ev_numbers = set(numbers_in(ev))
    for n in numbers_in(sentence):
        if n not in ev_numbers:
            return f"number_not_in_source:{n}"
    specific = specific_chemicals_in(sentence)
    if specific and not allow_chemicals:
        return "chemical_not_allowed:" + ",".join(specific)
    for c in chemicals_in(sentence):
        if c not in ev:
            return f"chemical_not_in_source:{c}"
    return None


CHEMICAL_SAFETY_LINE = "Read the product label and confirm with your nearest KVK or agriculture office before spraying."
