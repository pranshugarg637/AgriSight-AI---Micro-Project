"""
LLM integration via Ollama (local inference server, model: llama3.2 by default).

The LLM's role is strictly limited to (Section 14):
  - explaining the diagnosis
  - summarizing retrieved evidence
  - explaining symptoms/causes FROM the evidence
  - communicating uncertainty
  - citing sources
It never independently diagnoses the image, and it is explicitly instructed
never to invent facts, citations, or unsupported treatment advice.
"""
from __future__ import annotations

import json
import logging

import httpx

from app.config import get_settings
from app.rag.retrieval import RetrievedChunk

logger = logging.getLogger(__name__)


class LLMServiceError(Exception):
    """Raised when the LLM backend is unreachable or returns an error."""


SYSTEM_PROMPT = """You are an agricultural assistant helping explain a plant disease diagnosis to a farmer.

STRICT RULES YOU MUST FOLLOW:
1. Use ONLY the retrieved evidence provided below for any factual agricultural claim (symptoms, causes, spread, treatment). Do not invent facts.
2. Do not invent citations. Only reference the sources given to you.
3. Do not claim certainty when the classifier confidence is low or moderate -- reflect the stated confidence level honestly.
4. Do not prescribe specific pesticide/fungicide products or dosages unless that exact information appears in the retrieved evidence.
5. If the evidence is insufficient or absent, clearly state that reliable information could not be found, and recommend the farmer consult a qualified agricultural expert. Do not fill the gap with general knowledge.
6. You do NOT diagnose the image yourself -- a specialized computer vision model already produced the diagnosis and confidence score. Your job is only to explain and ground it in evidence.
7. Write in simple, farmer-friendly language. Avoid jargon where possible, and briefly explain any technical term you must use.

Structure your answer with these sections, in order, using the exact headings shown:
## What is happening?
## Why does the system think this?
## What can cause or spread it?
## What should you consider doing?
## Important caution
"""


def _build_user_prompt(crop: str, disease: str, confidence: float, confidence_level: str,
                        alternatives: list[str], gradcam_note: str,
                        evidence_chunks: list[RetrievedChunk], retrieval_status: str) -> str:
    lines = [
        f"Crop: {crop}",
        f"Diagnosed condition: {disease}",
        f"Model confidence: {confidence:.0%} ({confidence_level} confidence)",
    ]
    if alternatives:
        lines.append(f"Other possible conditions considered: {', '.join(alternatives)}")
    lines.append(f"Visual explanation note: {gradcam_note}")
    lines.append("")

    if retrieval_status == "success" and evidence_chunks:
        lines.append("RETRIEVED EVIDENCE (use only this for factual claims):")
        for i, chunk in enumerate(evidence_chunks, start=1):
            page_str = f", page {chunk.page_number}" if chunk.page_number else ""
            lines.append(
                f"[Evidence {i}] Source: \"{chunk.title}\" ({chunk.organization}{page_str})\n{chunk.text}"
            )
    else:
        lines.append(
            "RETRIEVED EVIDENCE: none available with sufficient relevance. "
            "You MUST state that reliable information could not be found in the "
            "agricultural knowledge base for this diagnosis, and recommend consulting "
            "a qualified agricultural expert. Do not provide any treatment/cause/spread "
            "details from your own general knowledge in this case."
        )

    lines.append("")
    lines.append("Now write the farmer-friendly explanation following the required section structure.")
    return "\n".join(lines)


def generate_grounded_explanation(
    crop: str, disease: str, confidence: float, confidence_level: str,
    alternatives: list[str], gradcam_note: str,
    evidence_chunks: list[RetrievedChunk], retrieval_status: str,
    mode: str = "full", candidates: list[tuple[str, str]] | None = None,
) -> str:
    settings = get_settings()
    if settings.TRUST_FIRST_ENABLED:
        return _generate_trust_first(crop, disease, confidence, confidence_level, evidence_chunks, retrieval_status,
                                     mode, candidates or [(crop, disease)])

    user_prompt = _build_user_prompt(
        crop, disease, confidence, confidence_level, alternatives, gradcam_note, evidence_chunks, retrieval_status
    )
    return _ollama_chat(SYSTEM_PROMPT, user_prompt)


def _ollama_chat(system: str, user: str, json_mode: bool = False) -> str:
    settings = get_settings()
    payload = {
        "model": settings.LLM_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "stream": False,
        "options": {"temperature": settings.LLM_TEMPERATURE},
    }
    if json_mode:
        payload["format"] = "json"

    url = f"{settings.OLLAMA_BASE_URL}/api/chat"

    try:
        with httpx.Client(timeout=settings.LLM_TIMEOUT_SECONDS) as client:
            response = client.post(url, json=payload)
            response.raise_for_status()
    except httpx.ConnectError as e:
        raise LLMServiceError(
            f"Could not connect to Ollama at {settings.OLLAMA_BASE_URL}. "
            "Make sure Ollama is running locally (`ollama serve`) and the model is pulled "
            f"(`ollama pull {settings.LLM_MODEL}`)."
        ) from e
    except httpx.TimeoutException as e:
        raise LLMServiceError(f"Ollama request timed out after {settings.LLM_TIMEOUT_SECONDS}s.") from e
    except httpx.HTTPStatusError as e:
        raise LLMServiceError(f"Ollama returned an error: {e.response.status_code} {e.response.text}") from e

    try:
        data = response.json()
        content = data["message"]["content"]
    except (json.JSONDecodeError, KeyError) as e:
        raise LLMServiceError(f"Unexpected response format from Ollama: {e}") from e

    return content


def check_ollama_health() -> dict:
    """Used by the /health and /model-status endpoints."""
    settings = get_settings()
    try:
        with httpx.Client(timeout=5) as client:
            response = client.get(f"{settings.OLLAMA_BASE_URL}/api/tags")
            response.raise_for_status()
            data = response.json()
            models = [m["name"] for m in data.get("models", [])]
            model_available = any(settings.LLM_MODEL in m for m in models)
            return {
                "ollama_reachable": True,
                "configured_model": settings.LLM_MODEL,
                "model_available": model_available,
                "available_models": models,
            }
    except Exception as e:
        return {
            "ollama_reachable": False,
            "configured_model": settings.LLM_MODEL,
            "model_available": False,
            "error": str(e),
        }


# ---------------------------------------------------------------------------
# Trust-first answers (structured, every claim cites its evidence)
# ---------------------------------------------------------------------------

SECTION_TITLES = {
    "what_it_is": "What it most likely is and how sure we are",
    "do_now": "Do this now",
    "only_if_confirmed": "Only if confirmed",
    "watch_for": "Watch for",
    "get_help": "When to get help",
}
GET_HELP_TEXT = (
    "If the problem spreads quickly, or you are not sure, show the leaf at your nearest Krishi Vigyan Kendra (KVK) "
    "or block/district agriculture office, or call the free Kisan Call Centre: 1800-180-1551 (6 am to 10 pm)."
)
SHARED_ONLY_CONFIRM = (
    "Treatment depends on which disease it is. Confirm first: answer the symptom questions, take a clearer photo, "
    "or show the leaf at your KVK or agriculture office."
)

TRUST_SYSTEM_PROMPT = """You help a farmer understand a plant problem, using ONLY the numbered evidence passages provided.

Rules (follow all of them):
1. Every claim must come from the evidence and must list the evidence number(s) it comes from.
2. Never add facts from your own knowledge. If the evidence does not say it, leave it out.
3. Never invent numbers, doses, spray intervals, waiting periods or product names. Copy them only if the evidence states them.
4. Short, simple sentences a farmer can follow. One idea per claim.
5. If the evidence says nothing useful for a section, return an empty list for it.
6. You did not look at the photo. Do not say how sure the diagnosis is; the system adds that.

Return ONLY JSON in exactly this shape:
{"what_it_is": [{"text": "...", "evidence": [1]}],
 "do_now": [{"text": "...", "evidence": [2]}],
 "only_if_confirmed": [{"text": "...", "evidence": [1, 3]}],
 "watch_for": [{"text": "...", "evidence": [2]}]}
- what_it_is: what this disease is and how it looks or spreads.
- do_now: safe steps the farmer can take now (field hygiene, removing affected leaves, watering practice ...).
- only_if_confirmed: disease-specific treatments, including any chemical named in the evidence.
- watch_for: signs that the problem is getting worse."""


class GroundedText(str):
    """Markdown answer that also carries its structured claims (for per-claim verification)."""

    claims: list | None = None
    header: str | None = None
    mode: str | None = None


def _how_sure(confidence_level: str) -> str:
    return {"high": "fairly sure", "low": "not sure"}.get(confidence_level, "cannot tell")


def answer_header(mode: str, crop: str, disease: str, confidence: float, confidence_level: str,
                  candidates: list[tuple[str, str]]) -> str:
    if mode == "shared_only":
        names = ", ".join(f"{d} ({c})" for c, d in candidates)
        return (f"It could be one of these: {names}. The photo is not clear enough to be sure which one, "
                "so only steps that are safe for all of them are shown.")
    return f"Most likely: {disease} on {crop} ({_how_sure(confidence_level)}, {confidence:.0%} model confidence)."


def render_answer(claims: list[dict], header: str | None, evidence_chunks=None, chemical_line: bool = False,
                  sources_differ: bool = False, mode: str | None = None) -> GroundedText:
    from app.trust.guard import CHEMICAL_SAFETY_LINE

    by = {k: [] for k in SECTION_TITLES}
    for c in claims:
        by.setdefault(c.get("section", "do_now"), []).append(c)
    lines = [f"## {SECTION_TITLES['what_it_is']}", header or ""]
    lines += [c["text"] for c in by["what_it_is"]]
    for key in ("do_now", "only_if_confirmed", "watch_for"):
        lines.append(f"## {SECTION_TITLES[key]}")
        items = by[key]
        if key == "only_if_confirmed" and mode == "shared_only":
            lines.append(SHARED_ONLY_CONFIRM)
            continue
        if items:
            lines += [f"- {c['text']}" for c in items]
        else:
            lines.append("Nothing verified to add from the sources.")
        if key == "only_if_confirmed" and chemical_line:
            lines.append(CHEMICAL_SAFETY_LINE)
    if sources_differ:
        lines.append("Sources differ on some points -- please confirm with an expert.")
    lines += [f"## {SECTION_TITLES['get_help']}", GET_HELP_TEXT]
    out = GroundedText("\n".join(lines))
    out.claims = claims
    out.header = header
    out.mode = mode
    return out


def insufficient_answer(policy=None) -> str:
    return "\n".join([
        f"## {SECTION_TITLES['what_it_is']}",
        "Reliable information for this problem was not found in the verified documents, so no treatment advice is given.",
        f"## {SECTION_TITLES['get_help']}",
        GET_HELP_TEXT,
    ])


def healthy_answer(crop: str) -> str:
    return "\n".join([
        f"## {SECTION_TITLES['what_it_is']}",
        f"No disease from the supported list was found on this {crop} leaf. "
        "This does not certify that the plant is healthy in every way -- the app only knows a fixed list of diseases.",
        f"## {SECTION_TITLES['watch_for']}",
        "If new spots, yellowing or wilting appear, take a new photo of the affected leaf.",
        f"## {SECTION_TITLES['get_help']}",
        GET_HELP_TEXT,
    ])


def parse_claims(raw: str) -> list[dict]:
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    claims = []
    for key in ("what_it_is", "do_now", "only_if_confirmed", "watch_for"):
        for item in data.get(key) or []:
            if isinstance(item, str):
                item = {"text": item, "evidence": []}
            if not isinstance(item, dict):
                continue
            text = str(item.get("text", "")).strip()
            ev = item.get("evidence") or []
            if isinstance(ev, (int, str)):
                ev = [ev]
            ids = []
            for e in ev:
                try:
                    ids.append(int(str(e).strip().strip("[]").replace("Evidence", "").strip()))
                except ValueError:
                    continue
            if text:
                claims.append({"section": key, "text": text, "evidence": ids})
    return claims


def _generate_trust_first(crop, disease, confidence, confidence_level, evidence_chunks, retrieval_status, mode, candidates):
    header = answer_header(mode, crop, disease, confidence, confidence_level, candidates)
    if retrieval_status != "success" or not evidence_chunks:
        return GroundedText(insufficient_answer())
    from app.trust.sources import chunk_source

    lines = []
    if mode == "shared_only":
        names = "; ".join(f"{d} of {c}" for c, d in candidates)
        lines.append(f"The problem could be any of: {names}. It is NOT known which one.")
        lines.append("Only give steps that the evidence recommends for ALL of these. only_if_confirmed MUST be an empty list. Do not name any chemical.")
    else:
        lines.append(f"Crop: {crop}. Problem: {disease}.")
    lines.append("")
    lines.append("EVIDENCE (cite these numbers):")
    for i, ch in enumerate(evidence_chunks, start=1):
        page = f", page {ch.page_number}" if ch.page_number else ""
        tier = chunk_source(ch).label
        lines.append(f"[{i}] {ch.title} ({ch.organization}{page}; {tier})\n{ch.text}")
    raw = _ollama_chat(TRUST_SYSTEM_PROMPT, "\n".join(lines), json_mode=True)
    try:
        claims = parse_claims(raw)
    except (ValueError, json.JSONDecodeError):
        logger.warning("Trust-first answer was not valid JSON; no unverifiable text is shown.")
        claims = []
    if mode == "shared_only":
        claims = [c for c in claims if c["section"] != "only_if_confirmed"]
    return render_answer(claims, header, evidence_chunks, mode=mode)
