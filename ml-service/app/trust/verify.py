"""
Trust-first verification of a generated answer.

Runs after the LLM and before the farmer sees anything:

1. Each agricultural claim is checked against the evidence it CITES (structured
   answers) or, for plain-text answers, against all retrieved evidence.
2. Number / chemical guard (app/trust/guard.py) -- invented doses, intervals or
   products are removed; chemicals are not allowed at all when the diagnosis is
   ambiguous or the evidence is weak.
3. NLI entailment (the existing faithfulness model) when it is available.
4. If two sources disagree about a kept claim, the answer says so.
5. If too little survives, the "not enough evidence" answer is used instead
   of padding.

The result carries a trust level for the UI:
    verified            strong evidence (Tier 1, or 2+ independent Tier 2
                        publishers) and every remaining claim NLI-checked
    partly_verified     some evidence, but weaker or not fully checked
    not_enough_evidence nothing reliable to say about treatment
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from app.config import get_settings
from app.trust.guard import check_sentence, specific_chemicals_in, CHEMICAL_SAFETY_LINE
from app.trust.sources import chunk_source

logger = logging.getLogger(__name__)

# Sections that contain agricultural facts (legacy headings + trust-first headings).
CHECKED_SECTIONS = {
    "what is happening?",
    "what can cause or spread it?",
    "what should you consider doing?",
    "do this now",
    "only if confirmed",
    "watch for",
}
# System-written sections (confidence wording, help contacts) are not checked.
SYSTEM_SECTIONS = {"why does the system think this?", "important caution", "what it most likely is and how sure we are", "when to get help"}

_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def _split(text: str) -> list[str]:
    return [s.strip() for s in _SENT.split(text.strip()) if s.strip()]


@dataclass
class TrustResult:
    level: str
    mode: str
    evidence_strength: str
    explanation: str | None
    removed: list[dict] = field(default_factory=list)
    kept_claims: int = 0
    nli_checked: bool = False
    sources_differ: bool = False
    why: list[str] = field(default_factory=list)
    tiers: dict = field(default_factory=dict)
    verified_sources: int = 0
    claims: list = field(default_factory=list)

    def to_schema(self):
        from app.schemas.prediction import TrustReport

        return TrustReport(
            level=self.level,
            mode=self.mode,
            evidence_strength=self.evidence_strength,
            removed_claims=self.removed,
            kept_claims=self.kept_claims,
            nli_checked=self.nli_checked,
            sources_differ=self.sources_differ,
            why=self.why,
            source_tiers={str(k): v for k, v in self.tiers.items()},
            verified_sources=self.verified_sources,
            claims=self.claims,
        )


def _readable(text: str) -> str:
    """PDF figure captions often come out in CAPITALS; NLI models read those badly."""
    letters = [c for c in text if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.6:
        text = text.lower()
    return " ".join(text.split())


def _premise_windows(text: str, max_windows: int = 40) -> list[str]:
    """
    NLI cross-encoders judge short premises far better than an 800-character
    chunk: the claim usually restates ONE or TWO sentences of the source. So
    each chunk is checked as a whole AND as single sentences and sentence
    pairs, and the best score counts (sentence-level premises, as in SummaC).
    The evidence is the same text -- nothing is added, it is only cut smaller.
    """
    t = _readable(text)
    sents = [x for x in re.split(r"(?<=[.!?;])\s+|\n+", t) if len(x.split()) >= 3]
    out = [t] + sents + [f"{a} {b}" for a, b in zip(sents, sents[1:])]
    seen, uniq = set(), []
    for w in out:
        if w not in seen:
            seen.add(w)
            uniq.append(w)
    return uniq[:max_windows]


def _chunk_scores(nli, texts: list[str], sentence: str) -> list[float] | None:
    """Best entailment score per retrieved chunk (over its windows), in ONE batched NLI call."""
    if nli is None or not texts:
        return None
    windows, owner = [], []
    for i, t in enumerate(texts):
        for w in _premise_windows(t):
            windows.append(w)
            owner.append(i)
    try:
        probs = nli.entailment(windows, sentence)
    except Exception as e:  # model error -> "not checked", never "supported"
        logger.warning("NLI check failed: %s", e)
        return None
    best = [0.0] * len(texts)
    for i, p in zip(owner, probs):
        best[i] = max(best[i], float(p))
    return best


def _entails(nli, premises: list[str], sentence: str, threshold: float) -> bool | None:
    scores = _chunk_scores(nli, premises, sentence)
    if scores is None:
        return None
    return max(scores, default=0.0) >= threshold


def _words(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(text).lower()))


def _is_label(text: str, header: str | None) -> bool:
    """A 'claim' that only repeats the disease / crop name ("Cedar apple rust") is a label, not a statement."""
    w = _words(text)
    return len(w.split()) <= 1 or (len(w.split()) <= 5 and bool(header) and w in _words(header))


def _contradicts(nli, premises: list[str], sentence: str) -> bool:
    fn = getattr(nli, "contradiction", None)
    if fn is None or len(premises) < 2:
        return False
    try:
        return max(fn(premises, sentence), default=0.0) >= 0.8
    except Exception:
        return False


def verify_answer(explanation, evidence_chunks: list, policy, assessment, retrieval_status: str, nli=None) -> TrustResult:
    s = get_settings()
    strength = assessment.strength if assessment else ("none" if not evidence_chunks else "weak")
    tiers = assessment.tier_counts if assessment else {}
    verified_sources = len({(getattr(c, "organization", ""), getattr(c, "filename", "")) for c in evidence_chunks if chunk_source(c).tier in (1, 2)})
    why = list(policy.reasons) if policy else []
    if strength == "weak":
        why.append("weak_evidence")

    if not explanation or retrieval_status != "success" or strength == "none":
        if retrieval_status != "success":
            why.append(retrieval_status)
        return TrustResult("not_enough_evidence", policy.mode if policy else "full", strength, explanation, why=why, tiers=tiers)

    allow_chem = bool(policy and policy.allow_chemicals) and strength == "strong"
    if policy and policy.allow_chemicals and strength != "strong":
        why.append("chemicals_need_stronger_source")
    texts = [c.text for c in evidence_chunks]
    claims = getattr(explanation, "claims", None)
    removed: list[dict] = []
    kept_claims: list[dict] = []
    kept = 0
    nli_used = False
    differ = False
    chem_kept = False

    if claims is not None:
        # Structured answer: each claim is checked against ITS cited chunks only.
        surviving = []
        header = getattr(explanation, "header", None)
        seen_texts = set()
        for cl in claims:
            key = _words(cl["text"])
            if _is_label(cl["text"], header) or key in seen_texts:
                continue  # a bare label or a repeat, not a new statement -- dropped silently
            ids = [i for i in cl.get("evidence", []) if isinstance(i, int) and 1 <= i <= len(evidence_chunks)]
            if not ids and nli is None:
                removed.append({"text": cl["text"], "reason": "no_citation"})
                continue
            cited = [texts[i - 1] for i in ids]
            guard_reason = None
            if ids:
                reason = guard_reason = check_sentence(cl["text"], cited, allow_chemicals=allow_chem)
                if reason and not reason.startswith("number_not_in_source") and not reason.startswith("chemical_not_in_source"):
                    removed.append({"text": cl["text"], "reason": reason})  # e.g. chemicals not allowed at all
                    continue
                if reason and nli is None:
                    removed.append({"text": cl["text"], "reason": reason})
                    continue
            thr = s.FAITHFULNESS_MIN_ENTAILMENT
            scores = _chunk_scores(nli, texts, cl["text"])
            ok = None if scores is None else (any(scores[i - 1] >= thr for i in ids) if ids else False)
            if ok is False:
                # Small local LLMs often cite the wrong passage number. If ANOTHER
                # retrieved passage clearly says it, keep the claim and cite that
                # passage instead; otherwise it is removed.
                better = [i for i in range(1, len(texts) + 1) if i not in ids and scores[i - 1] >= thr]
                if not better:
                    removed.append({"text": cl["text"], "reason": guard_reason or ("not_supported_by_cited_source" if ids else "no_citation")})
                    continue
                ids, cited, ok = better, [texts[i - 1] for i in better], True
                cl = {**cl, "citation_corrected": True}
            reason = check_sentence(cl["text"], cited, allow_chemicals=allow_chem)
            if reason:
                removed.append({"text": cl["text"], "reason": reason})
                continue
            nli_used = nli_used or ok is True
            if ok and _contradicts(nli, texts, cl["text"]):
                differ = True
            chem_kept = chem_kept or bool(specific_chemicals_in(cl["text"]))
            seen_texts.add(key)
            surviving.append({**cl, "evidence": ids})
            kept += 1
        from app.services.llm_service import render_answer

        text = render_answer(surviving, getattr(explanation, "header", None), evidence_chunks, chemical_line=chem_kept,
                             sources_differ=differ, mode=getattr(explanation, "mode", None) or (policy.mode if policy else None))
        kept_claims = surviving
    else:
        # Plain markdown answer: check every sentence of the agricultural sections.
        out, current = [], None
        for line in str(explanation).split("\n"):
            m = re.match(r"^\s*##\s+(.*)$", line)
            if m:
                current = m.group(1).strip().lower()
                out.append(line)
                continue
            if current not in CHECKED_SECTIONS or not line.strip():
                out.append(line)
                continue
            prefix = re.match(r"^\s*(?:[-*•]|\d+[.)])\s+", line)
            prefix = prefix.group(0) if prefix else ""
            keep = []
            for sent in _split(line[len(prefix):]):
                reason = check_sentence(sent, texts, allow_chemicals=allow_chem)
                if reason:
                    removed.append({"text": sent, "reason": reason})
                    continue
                keep.append(sent)
                kept += 1
                chem_kept = chem_kept or bool(specific_chemicals_in(sent))
            if keep:
                out.append(prefix + " ".join(keep))
        text = "\n".join(out)
        if chem_kept and CHEMICAL_SAFETY_LINE not in text:
            text = text.rstrip() + f"\n\n{CHEMICAL_SAFETY_LINE}"
        if removed:
            text = text.rstrip() + f"\n\n[{len(removed)} statement(s) were removed because the sources did not support them.]"

    if kept == 0:
        why.append("nothing_verified_left")
        from app.services.llm_service import insufficient_answer

        return TrustResult("not_enough_evidence", policy.mode if policy else "full", strength, insufficient_answer(policy), removed, 0, nli_used, differ, why, tiers, verified_sources)

    if differ:
        why.append("sources_differ")
    level = "verified" if strength == "strong" and nli_used and not differ and claims is not None else "partly_verified"
    if not nli_used:
        why.append("not_checked_by_nli")
    result = TrustResult(level, policy.mode if policy else "full", strength, text, removed, kept, nli_used, differ, why, tiers, verified_sources)
    result.claims = [{"section": c.get("section"), "text": c["text"], "sources": c.get("evidence", [])} for c in kept_claims]
    return result
