"""Symptom-question endpoints (Step 5)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.inference.confidence import ClassProbability, build_diagnosis
from app.pipeline import normalise_language
from app.symptoms.questions import QuestionSetError, bayes_update, find_question_set, should_ask

router = APIRouter()


class Candidate(BaseModel):
    class_key: str
    probability: float = Field(ge=0, le=1)


class RefineRequest(BaseModel):
    candidates: list[Candidate] = Field(min_length=2, max_length=10)
    answers: dict[str, str]
    language: str = "en"


@router.get("/questions")
async def get_questions(class_a: str = Query(..., max_length=160), class_b: str = Query(..., max_length=160),
                        language: str = "en"):
    qset = find_question_set(class_a, class_b)
    if not qset:
        raise HTTPException(status_code=404, detail="No cited question set exists for this pair.")
    return qset.public(normalise_language(language))


@router.post("/refine")
async def refine(req: RefineRequest):
    cands = [c.model_dump() for c in req.candidates]
    top2 = sorted(cands, key=lambda c: -c["probability"])[:2]
    qset = find_question_set(top2[0]["class_key"], top2[1]["class_key"])
    if not qset:
        raise HTTPException(status_code=404, detail="No cited question set exists for this pair.")
    try:
        updated = bayes_update(cands, qset, req.answers)
    except QuestionSetError as e:
        raise HTTPException(status_code=422, detail=str(e))
    # Same confidence tiers as the CNN (thresholds from config).
    diag = build_diagnosis([ClassProbability(c["class_key"], c["probability"]) for c in updated])
    crop, _, disease = diag.top_class.partition("___")
    return {
        "pair": qset.pair,
        "candidates": updated,
        "class_key": diag.top_class,
        "crop": crop.replace("_", " "),
        "diagnosis": disease.replace("_", " "),
        "confidence": diag.top_confidence,
        "confidence_level": diag.confidence_level,
        "is_reliable": diag.is_reliable,
        "confidence_message": diag.message,
        "still_close": should_ask(updated),
        "source_is_placeholder": qset.source_is_placeholder,
        "note": "Probabilities updated from your answers using documented question likelihoods. "
                "This is indicative, not a laboratory diagnosis.",
    }


class FollowupRequest(BaseModel):
    question: str = Field(min_length=2, max_length=300)
    candidates: list[Candidate] = Field(min_length=1, max_length=10)


@router.post("/followup")
async def followup(req: FollowupRequest):
    """A farmer's follow-up question, answered through the trust-first gates (app/trust/followup.py)."""
    from app.faithfulness.checker import get_nli_model
    from app.schemas.prediction import CandidateProbability, SourceCitation
    from app.trust.followup import answer_followup
    from app.trust.policy import decide_policy
    from app.trust.sources import chunk_source

    cands = sorted((c.model_dump() for c in req.candidates), key=lambda c: -c["probability"])
    diag = build_diagnosis([ClassProbability(c["class_key"], c["probability"]) for c in cands])
    top = []
    for c in cands[:5]:
        crop, _, disease = c["class_key"].partition("___")
        top.append(CandidateProbability(class_key=c["class_key"], crop=crop.replace("_", " "),
                                        disease=disease.replace("_", " "), probability=c["probability"]))
    policy = decide_policy(diag, top)
    try:
        ans = answer_followup(req.question, policy, diag.top_confidence, diag.confidence_level, nli=get_nli_model())
    except ValueError:
        raise HTTPException(status_code=422, detail="Please type a question.")
    return {
        "question": ans.question,
        "explanation": str(ans.explanation),
        "trust": ans.trust.to_schema().model_dump() if ans.trust else {"level": "not_enough_evidence", "mode": policy.mode},
        "retrieval_status": ans.retrieval_status,
        "sources": [
            SourceCitation(title=c.title, organization=c.organization, page=c.page_number, source_url=c.source_url or None,
                           relevance_score=c.relevance_score, excerpt=(c.text[:280] + "...") if len(c.text) > 280 else c.text,
                           tier=chunk_source(c).tier, tier_label=chunk_source(c).label).model_dump()
            for c in ans.chunks
        ],
    }
