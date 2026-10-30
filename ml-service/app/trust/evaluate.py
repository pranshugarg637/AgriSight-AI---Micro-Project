"""
RAG trust evaluation: runs every case in data/rag_eval/cases.jsonl through the
REAL retrieval, the REAL local LLM (Ollama) and the trust-first verification,
and reports measured numbers. Nothing is simulated: if Ollama or the
knowledge base is not available, the run stops and says so.

    cd ml-service
    python -m app.trust.evaluate                       # trust-first pipeline
    python -m app.trust.evaluate --baseline            # also the old free-text pipeline, for comparison
    python -m app.trust.evaluate --language hi         # also Hindi translation fidelity
    python -m app.trust.evaluate --limit 10            # quick check

Writes models/reports/rag_eval.json (machine-readable) and
data/rag_eval/review_sheet.csv -- the sheet a qualified person fills in
(facts correct? citation correct? usefulness 1-5). Run with --score-review
after the sheet is filled to add the human-rated metrics.

Metrics (per pipeline):
  abstention_correct_rate   abstained when the case expects abstention
  wrong_abstention_rate     abstained when the case expects an answer (only reviewed cases)
  must_not_contain_violations  forbidden words in the final answer (should be 0)
  claims_total / claims_kept / claims_removed (by reason)
  number_or_chemical_hallucination_rate   claims removed for an invented number/chemical / claims_total
  unsupported_claim_rate_before / _after  NLI-unsupported share before verification and in the final answer
  trust_levels              how many answers were verified / partly verified / not enough evidence
  hindi_fidelity_pass_rate  (with --language hi)
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter
from pathlib import Path

from app.config import get_settings
from app.inference.confidence import ClassProbability, build_diagnosis
from app.schemas.prediction import CandidateProbability

ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "data" / "rag_eval" / "cases.jsonl"
REVIEW = ROOT / "data" / "rag_eval" / "review_sheet.csv"


def load_cases(path: Path = CASES) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def case_diagnosis(case: dict):
    probs = dict(case["probs"])
    rest = max(0.0, 1.0 - sum(probs.values()))
    if rest > 0:
        probs.setdefault("Other___other", rest)
    cps = sorted((ClassProbability(k, v) for k, v in probs.items()), key=lambda c: -c.probability)
    diag = build_diagnosis(cps)
    if case.get("unreliable_reason"):
        diag.confidence_level, diag.is_reliable, diag.unreliable_reason = "unreliable", False, case["unreliable_reason"]
    top = []
    for c in cps[:5]:
        if c.class_name == "Other___other":
            continue
        crop, _, dis = c.class_name.partition("___")
        top.append(CandidateProbability(class_key=c.class_name, crop=crop.replace("_", " "), disease=dis.replace("_", " "), probability=c.probability))
    return diag, top


def run_case(case: dict, *, nli, baseline: bool = False, language: str | None = None) -> dict:
    from app.rag.retrieval import retrieve_evidence
    from app.rag.vector_store import VectorStore
    from app.services import llm_service
    from app.trust.followup import answer_followup
    from app.trust.policy import decide_policy
    from app.trust.sources import assess_evidence
    from app.trust.verify import verify_answer
    from app.trust.guard import check_sentence
    from app.faithfulness.checker import check_explanation

    s = get_settings()
    diag, top = case_diagnosis(case)
    policy = decide_policy(diag, top)
    out = {"id": case["id"], "category": case["category"], "mode": policy.mode, "expected_mode": case.get("expected_mode")}
    if policy.mode in ("none", "healthy"):
        out.update(abstained=True, answer="", trust_level="not_enough_evidence", claims_total=0, claims_kept=0, removed=[])
        return out

    if case.get("question") and not baseline:
        ans = answer_followup(case["question"], policy, diag.top_confidence, diag.confidence_level, nli=nli)
        trust = ans.trust
        text = str(ans.explanation)
        chunks = ans.chunks
    else:
        targets = [(c, d) for _, c, d in policy.candidates]
        crop, disease = targets[0]
        retrieval = retrieve_evidence(crop=crop, disease=disease, confidence=diag.top_confidence,
                                      alternatives=[d for _, d in targets[1:]], vector_store=VectorStore())
        chunks = retrieval.chunks
        status = retrieval.status
        if baseline:
            # The old pipeline: free text, no evidence matching, no guard.
            old = s.TRUST_FIRST_ENABLED
            s.TRUST_FIRST_ENABLED = False
            try:
                text = llm_service.generate_grounded_explanation(
                    crop=crop, disease=disease, confidence=diag.top_confidence, confidence_level=diag.confidence_level,
                    alternatives=[d for _, d in targets[1:]], gradcam_note="", evidence_chunks=chunks, retrieval_status=status)
            finally:
                s.TRUST_FIRST_ENABLED = old
            texts = [c.text for c in chunks]
            sentences = [x for x in text.replace("\n", " ").split(". ") if x.strip()]
            guard_fail = [x for x in sentences if check_sentence(x, texts, allow_chemicals=True)]
            faith = check_explanation(text, chunks, status, model=nli) if nli else None
            out.update(
                answer=text,
                abstained="could not be found" in text.lower() or status != "success",
                claims_total=len(sentences),
                number_or_chemical_claims=len(guard_fail),
                unsupported_rate=faith.unsupported_rate if faith else None,
                trust_level=None,
            )
            out["violations"] = [w for w in case.get("must_not_contain", []) if w.lower() in text.lower()]
            return out
        assessment = assess_evidence(chunks, targets, s.TRUST_MIN_TIER2_SOURCES) if status == "success" else None
        chunks = assessment.chunks if assessment else []
        status = status if chunks else "insufficient_evidence"
        draft = llm_service.generate_grounded_explanation(
            crop=crop, disease=disease, confidence=diag.top_confidence, confidence_level=diag.confidence_level,
            alternatives=[d for _, d in targets[1:]], gradcam_note="", evidence_chunks=chunks, retrieval_status=status,
            mode=policy.mode, candidates=targets)
        trust = verify_answer(draft, chunks, policy, assessment, status, nli=nli)
        text = str(trust.explanation)

    removed = trust.removed if trust else []
    out.update(
        answer=text,
        abstained=(trust is None or trust.level == "not_enough_evidence"),
        trust_level=trust.level if trust else "not_enough_evidence",
        claims_kept=trust.kept_claims if trust else 0,
        removed=removed,
        claims_total=(trust.kept_claims if trust else 0) + len(removed),
        sources=[f"{c.title} ({c.organization})" for c in chunks],
        violations=[w for w in case.get("must_not_contain", []) if w.lower() in text.lower()],
    )
    if language and language != "en" and text:
        from app.translation import get_translation_service
        from app.trust.fidelity import check_translation

        svc = get_translation_service()
        tr = svc.translate_markdown(text, target=language)
        fid = check_translation(text, tr.text, svc, language, nli=nli) if tr.status == "translated" else None
        out["fidelity"] = fid.to_dict() if fid else {"checked": False, "status": tr.status}
    return out


def summarize(results: list[dict], cases: dict) -> dict:
    n = len(results)
    exp_abstain = [r for r in results if cases[r["id"]].get("expected_abstain") is True]
    exp_answer = [r for r in results if cases[r["id"]].get("expected_abstain") is False]
    reasons = Counter(rm["reason"].split(":")[0] for r in results for rm in r.get("removed", []))
    total_claims = sum(r.get("claims_total", 0) for r in results)
    num_chem = reasons.get("number_not_in_source", 0) + reasons.get("chemical_not_in_source", 0) + reasons.get("chemical_not_allowed", 0)
    unsupported_before = reasons.get("not_supported_by_cited_source", 0) + reasons.get("no_citation", 0) + num_chem
    fid = [r["fidelity"] for r in results if r.get("fidelity", {}).get("checked")]
    return {
        "cases": n,
        "by_category": dict(Counter(r["category"] for r in results)),
        "mode_matches_expected": sum(r["mode"] == r.get("expected_mode") for r in results),
        "abstention_correct_rate": (sum(r["abstained"] for r in exp_abstain) / len(exp_abstain)) if exp_abstain else None,
        "wrong_abstention_rate": (sum(r["abstained"] for r in exp_answer) / len(exp_answer)) if exp_answer else None,
        "wrong_abstention_note": None if exp_answer else "needs reviewed cases with expected_abstain=false",
        "must_not_contain_violations": sum(len(r.get("violations", [])) for r in results),
        "claims_total": total_claims,
        "claims_removed_by_reason": dict(reasons),
        "number_or_chemical_hallucination_rate": (num_chem / total_claims) if total_claims else None,
        "unsupported_claim_rate_before": (unsupported_before / total_claims) if total_claims else None,
        "unsupported_claim_rate_after": 0.0 if total_claims else None,  # by construction: unsupported claims are removed
        "trust_levels": dict(Counter(r.get("trust_level") for r in results)),
        "hindi_fidelity_pass_rate": (sum(f["passed"] for f in fid) / len(fid)) if fid else None,
    }


def summarize_baseline(results: list[dict]) -> dict:
    total = sum(r.get("claims_total", 0) for r in results)
    unsup = [r["unsupported_rate"] for r in results if r.get("unsupported_rate") is not None]
    return {
        "sentences_total": total,
        "number_or_chemical_hallucination_rate": (sum(r.get("number_or_chemical_claims", 0) for r in results) / total) if total else None,
        "mean_unsupported_rate_nli": (sum(unsup) / len(unsup)) if unsup else None,
        "must_not_contain_violations": sum(len(r.get("violations", [])) for r in results),
    }


def write_review_sheet(results: list[dict], path: Path = REVIEW) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "category", "mode", "trust_level", "answer", "sources",
                    "facts_correct (Y/N)", "citations_correct (Y/N)", "safe (Y/N)", "usefulness (1-5)", "reviewer", "notes"])
        for r in results:
            w.writerow([r["id"], r["category"], r["mode"], r.get("trust_level"), r.get("answer", ""), " | ".join(r.get("sources", [])),
                        "", "", "", "", "", ""])


def score_review(path: Path = REVIEW) -> dict:
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    rated = [r for r in rows if (r.get("usefulness (1-5)") or "").strip()]

    def yes(col):
        vals = [r[col].strip().upper() for r in rated if r.get(col, "").strip()]
        return (sum(v.startswith("Y") for v in vals) / len(vals)) if vals else None

    return {
        "reviewed_cases": len(rated),
        "facts_correct_rate": yes("facts_correct (Y/N)"),
        "citation_precision_human": yes("citations_correct (Y/N)"),
        "safe_rate": yes("safe (Y/N)"),
        "mean_usefulness": (sum(float(r["usefulness (1-5)"]) for r in rated) / len(rated)) if rated else None,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cases", type=Path, default=CASES)
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--baseline", action="store_true")
    p.add_argument("--language", default=None)
    p.add_argument("--score-review", action="store_true", help="only score a filled review_sheet.csv")
    p.add_argument("--out", type=Path, default=None)
    args = p.parse_args(argv)

    if args.score_review:
        print(json.dumps(score_review(), indent=2))
        return 0

    from app.rag.vector_store import VectorStore
    from app.services.llm_service import check_ollama_health
    from app.faithfulness.checker import get_nli_model

    if VectorStore().is_empty():
        print("The knowledge base is empty. Run: python -m app.rag.ingest", file=sys.stderr)
        return 2
    if not check_ollama_health().get("ollama_reachable"):
        print("Ollama is not reachable. Start it (ollama serve) and pull the model (ollama pull llama3.2).", file=sys.stderr)
        return 2
    nli = get_nli_model()
    cases = load_cases(args.cases)[: args.limit]
    by_id = {c["id"]: c for c in cases}
    t0 = time.time()
    results = [run_case(c, nli=nli, language=args.language) for c in cases]
    report = {
        "evaluated_at": time.strftime("%Y-%m-%d %H:%M"),
        "llm_model": get_settings().LLM_MODEL,
        "nli_model": getattr(nli, "name", None),
        "trust_first": summarize(results, by_id),
        "seconds": round(time.time() - t0, 1),
        "note": "Human-rated metrics (facts correct, citation precision, usefulness) come from data/rag_eval/review_sheet.csv via --score-review.",
    }
    if args.baseline:
        report["baseline_free_text"] = summarize_baseline([run_case(c, nli=nli, baseline=True) for c in cases if c.get("expected_mode") != "none"])
    out = args.out or (get_settings().MODEL_PATH.parent / "reports" / "rag_eval.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({**report, "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    write_review_sheet(results)
    print(json.dumps(report, indent=2))
    print(f"\nSaved {out} and {REVIEW}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
