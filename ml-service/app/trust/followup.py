"""
Follow-up question from the farmer ("Can I still eat the fruit?", "How often
should I spray?"), answered through the SAME trust-first gates as the main
answer: diagnosis-controlled mode, evidence matched to the crop/disease,
source tiers, structured claims with evidence ids, number/chemical guard and
per-claim verification. If the documents do not answer the question, the
answer says so -- it never falls back to the LLM's own knowledge.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from app.config import get_settings
from app.rag.retrieval import RetrievalResult, _to_chunk
from app.rag.vector_store import VectorStore
from app.services.llm_service import (
    LLMServiceError,
    TRUST_SYSTEM_PROMPT,
    _ollama_chat,
    answer_header,
    insufficient_answer,
    parse_claims,
    render_answer,
)
from app.trust.policy import AdvicePolicy
from app.trust.sources import assess_evidence, chunk_source
from app.trust.verify import verify_answer

logger = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 300


@dataclass
class FollowupAnswer:
    question: str
    explanation: str
    trust: object
    chunks: list
    retrieval_status: str


def retrieve_for_question(question: str, targets: list[tuple[str, str]], store=None) -> RetrievalResult:
    s = get_settings()
    store = store or VectorStore()
    if store.is_empty():
        return RetrievalResult(status="knowledge_base_empty")
    crop, disease = targets[0]
    query = f"{crop} {disease} {question}"
    if s.RAG_RETRIEVAL_MODE == "hybrid":
        from app.rag.hybrid import hybrid_search

        hits = hybrid_search(store, query, top_k=s.RAG_TOP_K, alpha=s.RAG_HYBRID_ALPHA)
        chunks = [_to_chunk(h["text"], h["metadata"], h["relevance"], h["bm25"], h["hybrid"]) for h in hits]
    else:
        raw = store.query(query, top_k=s.RAG_TOP_K)
        chunks = [_to_chunk(d, m, 1.0 / (1.0 + dist)) for d, m, dist in zip(raw["documents"][0], raw["metadatas"][0], raw["distances"][0])]
    relevant = [c for c in chunks if c.relevance_score >= s.RAG_MIN_RELEVANCE_SCORE]
    return RetrievalResult(status="success" if relevant else "insufficient_evidence", chunks=relevant, query_used=query)


def answer_followup(question: str, policy: AdvicePolicy, confidence: float, confidence_level: str,
                    retrieve=retrieve_for_question, chat=_ollama_chat, nli=None) -> FollowupAnswer:
    question = " ".join(str(question or "").split())[:MAX_QUESTION_CHARS]
    if not question:
        raise ValueError("empty question")
    s = get_settings()
    if policy.mode == "none":
        return FollowupAnswer(question, insufficient_answer(policy), None, [], "skipped_low_confidence")
    targets = [(crop, dis) for _, crop, dis in policy.candidates] or []
    if not targets:
        return FollowupAnswer(question, insufficient_answer(policy), None, [], "insufficient_evidence")
    retrieval = retrieve(question, targets)
    assessment = assess_evidence(retrieval.chunks, targets, s.TRUST_MIN_TIER2_SOURCES) if retrieval.status == "success" else None
    chunks = assessment.chunks if assessment else []
    status = "success" if chunks else ("knowledge_base_empty" if retrieval.status == "knowledge_base_empty" else "insufficient_evidence")
    header = answer_header(policy.mode, targets[0][0], targets[0][1], confidence, confidence_level, targets)
    if status != "success":
        trust = verify_answer(None, [], policy, assessment, status, nli=None)
        return FollowupAnswer(question, insufficient_answer(policy), trust, [], status)

    lines = [f"FARMER QUESTION: {question}",
             "Answer ONLY this question, using only the evidence. If the evidence does not answer it, return empty lists."]
    if policy.mode == "shared_only":
        lines.append("The disease is NOT confirmed (it could be: " + "; ".join(f"{d} of {c}" for c, d in targets) +
                     "). only_if_confirmed MUST be empty. Do not name any chemical.")
    lines.append("EVIDENCE (cite these numbers):")
    for i, ch in enumerate(chunks, start=1):
        lines.append(f"[{i}] {ch.title} ({ch.organization}; {chunk_source(ch).label})\n{ch.text}")
    try:
        raw = chat(TRUST_SYSTEM_PROMPT, "\n".join(lines), json_mode=True)
        claims = parse_claims(raw)
    except (ValueError, LLMServiceError) as e:
        logger.warning("Follow-up answer unavailable: %s", e)
        claims = []
    if policy.mode == "shared_only":
        claims = [c for c in claims if c["section"] != "only_if_confirmed"]
    draft = render_answer(claims, header, chunks, mode=policy.mode)
    trust = verify_answer(draft, chunks, policy, assessment, status, nli=nli)
    return FollowupAnswer(question, trust.explanation, trust, chunks, status)
