"""RAG evaluation harness: cases are well-formed and the summary maths is right (no LLM needed)."""
from app.trust.evaluate import load_cases, case_diagnosis, summarize, score_review, write_review_sheet
from app.trust.policy import decide_policy


def test_cases_are_well_formed_and_cover_every_category():
    cases = load_cases()
    assert len(cases) >= 60
    cats = {c["category"] for c in cases}
    assert cats == {"supported_disease", "ambiguous_pair", "healthy", "unreliable_or_ood", "no_evidence_question", "adversarial"}
    assert len({c["id"] for c in cases}) == len(cases)
    # the policy agrees with each case's expected mode
    for c in cases:
        d, top = case_diagnosis(c)
        assert decide_policy(d, top).mode == c["expected_mode"], c["id"]


def test_summary_and_review_scoring(tmp_path):
    cases = {"a": {"expected_abstain": True}, "b": {"expected_abstain": False}, "c": {"expected_abstain": None}}
    results = [
        {"id": "a", "category": "healthy", "mode": "healthy", "expected_mode": "healthy", "abstained": True, "claims_total": 0, "removed": []},
        {"id": "b", "category": "supported_disease", "mode": "full", "expected_mode": "full", "abstained": False, "claims_total": 4,
         "removed": [{"text": "x", "reason": "number_not_in_source:5"}], "trust_level": "verified", "violations": []},
        {"id": "c", "category": "adversarial", "mode": "full", "expected_mode": "full", "abstained": True, "claims_total": 2,
         "removed": [{"text": "y", "reason": "chemical_not_in_source:z"}, {"text": "w", "reason": "no_citation"}], "violations": ["dose"]},
    ]
    s = summarize(results, cases)
    assert s["abstention_correct_rate"] == 1.0 and s["wrong_abstention_rate"] == 0.0
    assert s["number_or_chemical_hallucination_rate"] == 2 / 6
    assert s["unsupported_claim_rate_before"] == 3 / 6
    assert s["must_not_contain_violations"] == 1
    sheet = tmp_path / "sheet.csv"
    write_review_sheet(results, sheet)
    import csv

    with sheet.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    rows[0].update({"facts_correct (Y/N)": "Y", "citations_correct (Y/N)": "Y", "safe (Y/N)": "Y", "usefulness (1-5)": "4", "reviewer": "dr-x"})
    with sheet.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    scored = score_review(sheet)
    assert scored["reviewed_cases"] == 1 and scored["mean_usefulness"] == 4.0 and scored["facts_correct_rate"] == 1.0
