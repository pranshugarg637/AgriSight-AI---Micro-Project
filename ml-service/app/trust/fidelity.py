"""
Translation fidelity: the Hindi (or other) answer must say the same thing as
the verified English answer.

Method: back-translate the translation into English with the same service,
then check
  1. every number in the English answer is still present in the translation
     (Devanagari digits are normalised) -- doses and intervals must not change;
  2. every chemical / product name in the English answer survives (in the
     translation itself or its back-translation);
  3. if the NLI model is loaded, each English sentence of the agricultural
     sections is entailed by the back-translated text of the same section.

If any check fails the caller shows the English answer with a warning instead
of a possibly wrong translation. Machine back-translation is itself imperfect,
so a pass is evidence, not proof -- native-speaker review is still required
(docs/HUMAN_TODO.md).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from app.trust.guard import numbers_in, specific_chemicals_in

logger = logging.getLogger(__name__)

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


@dataclass
class FidelityResult:
    checked: bool
    passed: bool
    reasons: list[str] = field(default_factory=list)
    nli_checked: bool = False

    def to_dict(self) -> dict:
        return {"checked": self.checked, "passed": self.passed, "reasons": self.reasons, "nli_checked": self.nli_checked}


def _sections(md: str) -> dict[int, str]:
    """Body text of each '## ' section, by position (headings are translated too)."""
    out, idx, buf = {}, -1, []
    for line in (md or "").split("\n"):
        if re.match(r"^\s*##\s+", line):
            if idx >= 0:
                out[idx] = " ".join(buf)
            idx, buf = idx + 1, []
        elif idx >= 0:
            buf.append(line)
    if idx >= 0:
        out[idx] = " ".join(buf)
    return out


def check_translation(english: str, translated: str | None, service, language: str, nli=None) -> FidelityResult:
    if not translated:
        return FidelityResult(checked=False, passed=False, reasons=["no_translation"])
    reasons = []
    norm_tr = translated.translate(_DEVANAGARI_DIGITS)
    en_numbers = numbers_in(english)
    tr_numbers = numbers_in(norm_tr)
    for n in set(en_numbers):
        if en_numbers.count(n) > tr_numbers.count(n):
            reasons.append(f"number_changed:{n}")

    try:
        back = service.translate_markdown(translated, target="en", source=language)
        back_text = back.text if back and back.status == "translated" else None
    except Exception as e:  # back-translation unavailable -> numbers-only check
        logger.warning("Back-translation failed: %s", e)
        back_text = None

    for chem in specific_chemicals_in(english):
        if chem not in norm_tr.lower() and (back_text is None or chem not in back_text.lower()):
            reasons.append(f"chemical_lost:{chem}")

    nli_checked = False
    if nli is not None and back_text:
        en_sec, back_sec = _sections(english), _sections(back_text)
        for i, body in en_sec.items():
            sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+", body) if x.strip()]
            for sent in sents:
                if not back_sec.get(i):
                    continue
                try:
                    if max(nli.entailment([back_sec[i]], sent), default=0.0) < 0.5:
                        reasons.append("meaning_changed")
                        break
                    nli_checked = True
                except Exception:
                    break
    return FidelityResult(checked=True, passed=not reasons, reasons=reasons, nli_checked=nli_checked)
