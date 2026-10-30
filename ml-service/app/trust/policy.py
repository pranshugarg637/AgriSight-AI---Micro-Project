"""
Diagnosis-controlled advice: how much the assistant is allowed to say.

    full         reliable diagnosis -> disease-specific, verified advice
    shared_only  ambiguous diagnosis -> only steps the sources give for EVERY
                 candidate disease + how to tell them apart; no chemicals
    none         unreliable / out-of-distribution / not a leaf -> no disease
                 name, no treatment (the pipeline stops before the LLM)
    healthy      no supported disease found -> no treatment advice, and the
                 plant is NOT certified healthy in general

The LLM must never receive a disease name the system is not confident in, so
in `shared_only` mode it only ever sees the candidate set, never one
"answer".
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class AdvicePolicy:
    mode: str
    candidates: list[tuple[str, str, str]] = field(default_factory=list)  # (class_key, crop, disease)
    reasons: list[str] = field(default_factory=list)

    @property
    def allow_chemicals(self) -> bool:
        return self.mode == "full"


def is_healthy(class_key: str | None) -> bool:
    return bool(class_key) and class_key.lower().endswith("healthy")


def decide_policy(diagnosis, top_candidates, alternatives=None, conformal_set=None, look_check=None) -> AdvicePolicy:
    """
    diagnosis: DiagnosisResult (confidence_level, is_reliable, top_class, unreliable_reason)
    top_candidates: [CandidateProbability] sorted by probability
    conformal_set: optional list of class keys (prediction set); size > 1 = ambiguous
    look_check: optional dict with "downgraded": bool
    """
    level = getattr(diagnosis, "confidence_level", "unreliable")
    reasons = []
    if level == "unreliable" or getattr(diagnosis, "unreliable_reason", None):
        return AdvicePolicy("none", [], [getattr(diagnosis, "unreliable_reason", None) or "low_confidence"])

    top_key = diagnosis.top_class
    if level == "high" and is_healthy(top_key) and not (conformal_set and len(conformal_set) > 1):
        return AdvicePolicy("healthy", [], ["healthy_class"])

    ambiguous = level != "high"
    if level != "high":
        reasons.append("confidence_not_high")
    if conformal_set and len(conformal_set) > 1:
        ambiguous = True
        reasons.append("several_possible_diseases")
    if look_check and look_check.get("downgraded"):
        ambiguous = True
        reasons.append("attention_off_target")

    if not ambiguous:
        c = top_candidates[0]
        return AdvicePolicy("full", [(c.class_key, c.crop, c.disease)], ["reliable"])

    keys = list(conformal_set) if conformal_set and len(conformal_set) > 1 else None
    cands = []
    for c in top_candidates:
        if keys is not None and c.class_key not in keys:
            continue
        if keys is None and c is not top_candidates[0] and c.probability < 0.10:
            continue
        if is_healthy(c.class_key):
            continue
        cands.append((c.class_key, c.crop, c.disease))
        if len(cands) >= 3:
            break
    return AdvicePolicy("shared_only", cands or [(top_candidates[0].class_key, top_candidates[0].crop, top_candidates[0].disease)], reasons)
