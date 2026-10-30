"""Trust-first answers: policy, source tiers, matching, guards, verification, fidelity, pipeline."""
import pytest

from app.inference.confidence import ClassProbability, build_diagnosis
from app.rag.retrieval import RetrievalResult, RetrievedChunk
from app.schemas.prediction import CandidateProbability
from app.trust.policy import decide_policy
from app.trust.sources import classify_source, chunk_matches, assess_evidence
from app.trust.guard import check_sentence, chemicals_in, numbers_in, CHEMICAL_SAFETY_LINE
from app.trust.verify import verify_answer
from app.trust.fidelity import check_translation
from app.services.llm_service import parse_claims, render_answer, answer_header, insufficient_answer
from app.translation.service import TranslationService


def ch(text, title="Tomato Late Blight Management", org="Purdue University Extension", url="https://extension.purdue.edu/x",
       crop="General", disease="General", filename="tomato_late_blight_purdue.pdf"):
    return RetrievedChunk(text=text, relevance_score=0.8, filename=filename, title=title, organization=org, crop=crop,
                          disease=disease, page_number=1, source_url=url, document_type="guide")


def diag(probs):
    cps = sorted((ClassProbability(k, v) for k, v in probs.items()), key=lambda c: -c.probability)
    return build_diagnosis(cps), [CandidateProbability(class_key=c.class_name, crop=c.class_name.split("___")[0].replace("_", " "),
                                                       disease=c.class_name.split("___")[1].replace("_", " "), probability=c.probability) for c in cps]


# ---------------- policy ----------------
def test_policy_modes():
    d, c = diag({"Tomato___Late_blight": 0.93, "Tomato___Early_blight": 0.05, "Tomato___healthy": 0.02})
    assert decide_policy(d, c).mode == "full"
    d, c = diag({"Tomato___Late_blight": 0.66, "Tomato___Early_blight": 0.30, "Tomato___healthy": 0.04})
    p = decide_policy(d, c)
    assert p.mode == "shared_only" and not p.allow_chemicals
    assert [k for k, _, _ in p.candidates] == ["Tomato___Late_blight", "Tomato___Early_blight"]
    d, c = diag({"Tomato___Late_blight": 0.40, "Tomato___Early_blight": 0.35, "Tomato___healthy": 0.25})
    assert decide_policy(d, c).mode == "none"
    d, c = diag({"Tomato___healthy": 0.95, "Tomato___Late_blight": 0.05})
    assert decide_policy(d, c).mode == "healthy"
    # high confidence but a 2-class conformal set or attention off target -> ambiguous
    d, c = diag({"Tomato___Late_blight": 0.93, "Tomato___Early_blight": 0.05, "Tomato___healthy": 0.02})
    assert decide_policy(d, c, conformal_set=["Tomato___Late_blight", "Tomato___Early_blight"]).mode == "shared_only"
    assert decide_policy(d, c, look_check={"downgraded": True}).mode == "shared_only"


# ---------------- sources ----------------
def test_source_tiers():
    assert classify_source("ICAR-Indian Institute of Horticultural Research", "", "").tier == 1
    assert classify_source("Some office", "", "https://agriwelfare.gov.in/x").tier == 1
    assert classify_source("Tamil Nadu Agricultural University", "", "").tier == 1
    assert classify_source("Purdue University Extension", "", "https://extension.purdue.edu").tier == 2
    assert classify_source("Org", "Guide", "").tier == 3
    assert classify_source("Sample Org (placeholder)", "", "https://x.gov.in").tier == 3  # placeholder never counts
    assert classify_source("Org", "", "", explicit_tier=1).tier == 1


def test_chunk_matching_uses_metadata_title_or_text():
    assert chunk_matches(ch("Late blight lesions...", crop="Tomato", disease="Late blight"), "Tomato", "Late blight")
    assert not chunk_matches(ch("x", crop="Tomato", disease="Early blight"), "Tomato", "Late blight")
    assert chunk_matches(ch("General hygiene."), "Tomato", "Late blight")  # title + filename say tomato late blight
    other = ch("Apple scab causes olive spots on apple leaves.", title="Apple Scab", filename="apple_scab.pdf")
    assert not chunk_matches(other, "Tomato", "Late blight")
    corn = ch("Gray leaf spot of corn is favoured by humidity.", title="Corn diseases", filename="corn_diseases.pdf")
    assert chunk_matches(corn, "Corn (maize)", "Cercospora leaf spot Gray leaf spot")


def test_evidence_strength():
    purdue = ch("Late blight text", org="Purdue University Extension")
    cornell = ch("Late blight text", org="Cornell University", url="https://cornell.edu")
    icar = ch("Late blight text", org="ICAR-IIHR", url="https://iihr.res.in")
    t = [("Tomato", "Late blight")]
    assert assess_evidence([purdue], t).strength == "weak"
    assert assess_evidence([purdue, ch("Late blight 2", org="Purdue University Extension", filename="b.pdf")], t).strength == "weak"
    assert assess_evidence([purdue, cornell], t).strength == "strong"
    assert assess_evidence([icar], t).strength == "strong"
    unrelated = ch("Apple scab", title="Apple Scab", filename="apple.pdf")
    a = assess_evidence([unrelated], t)
    assert a.strength == "none" and a.filtered_out == 1


# ---------------- guard ----------------
def test_number_and_chemical_guard():
    ev = ["Spray mancozeb at 2.5 g per litre every 7 days when late blight appears."]
    assert check_sentence("Spray mancozeb at 2.5 g per litre.", ev) is None
    assert check_sentence("Spray mancozeb at 3 g per litre.", ev).startswith("number_not_in_source")
    assert check_sentence("Use metalaxyl.", ev).startswith("chemical_not_in_source")
    assert check_sentence("Spray mancozeb.", ev, allow_chemicals=False).startswith("chemical_not_allowed")
    assert check_sentence("Remove infected leaves.", ev, allow_chemicals=False) is None
    assert "mancozeb" in chemicals_in("Mancozeb 75 WP") and "propiconazole" in chemicals_in("propiconazole")
    assert numbers_in("2.5 g and 7 days") == ["2.5", "7"]


# ---------------- generation helpers ----------------
def test_parse_and_render_structured_answer():
    raw = '{"what_it_is": [{"text": "Late blight is caused by a water mould.", "evidence": [1]}], "do_now": ["Remove infected leaves."], "only_if_confirmed": [{"text": "x", "evidence": "2"}], "watch_for": []}'
    claims = parse_claims(raw)
    assert [c["section"] for c in claims] == ["what_it_is", "do_now", "only_if_confirmed"]
    assert claims[1]["evidence"] == [] and claims[2]["evidence"] == [2]
    header = answer_header("full", "Tomato", "Late blight", 0.93, "high", [])
    md = render_answer(claims[:1], header, mode="full")
    assert md.startswith("## What it most likely is and how sure we are\nMost likely: Late blight on Tomato (fairly sure, 93%")
    assert "## When to get help" in md and "1800-180-1551" in md
    shared = render_answer([], answer_header("shared_only", "", "", 0.6, "low", [("Tomato", "Late blight"), ("Tomato", "Early blight")]), mode="shared_only")
    assert "It could be one of these" in shared and "Treatment depends on which disease it is" in shared
    assert "Reliable information" in insufficient_answer()
    with pytest.raises(ValueError):
        parse_claims("[1, 2]")


class FakeNLI:
    name = "fake"

    def entailment(self, premises, hypothesis):
        return [1.0 if hypothesis.lower().rstrip(".") in p.lower() else 0.0 for p in premises]


def _structured(claims, mode="full"):
    header = answer_header(mode, "Tomato", "Late blight", 0.93, "high", [("Tomato", "Late blight")])
    return render_answer(claims, header, mode=mode)


def test_verify_structured_claims_against_their_own_sources():
    chunks = [
        ch("Late blight spreads in cool wet weather. Remove infected leaves.", org="ICAR-IIHR", url="https://iihr.res.in"),
        ch("Spray mancozeb at 2.5 g per litre when late blight appears.", org="Purdue University Extension"),
    ]
    claims = [
        {"section": "what_it_is", "text": "Late blight spreads in cool wet weather.", "evidence": [1]},
        {"section": "do_now", "text": "Remove infected leaves.", "evidence": [1]},
        {"section": "do_now", "text": "Water the plants every evening.", "evidence": [2]},  # no passage says this -> removed
        {"section": "only_if_confirmed", "text": "Spray mancozeb at 2.5 g per litre when late blight appears.", "evidence": [2]},
        {"section": "only_if_confirmed", "text": "Spray mancozeb at 5 g per litre.", "evidence": [2]},  # invented dose
        {"section": "watch_for", "text": "Burn the whole field.", "evidence": []},  # no citation
    ]
    d, c = diag({"Tomato___Late_blight": 0.93, "Tomato___Early_blight": 0.05, "Tomato___healthy": 0.02})
    policy = decide_policy(d, c)
    assessment = assess_evidence(chunks, [("Tomato", "Late blight")])
    res = verify_answer(_structured(claims), chunks, policy, assessment, "success", nli=FakeNLI())
    reasons = sorted(r["reason"].split(":")[0] for r in res.removed)
    assert reasons == ["no_citation", "not_supported_by_cited_source", "number_not_in_source"]
    assert res.kept_claims == 3
    assert res.level == "verified" and res.evidence_strength == "strong"
    assert "mancozeb at 2.5 g" in res.explanation
    assert CHEMICAL_SAFETY_LINE in res.explanation
    assert [c["sources"] for c in res.claims] == [[1], [1], [2]]


def test_verify_ambiguous_blocks_chemicals_and_weak_evidence_is_only_partly_verified():
    chunks = [ch("Remove infected leaves. Spray mancozeb when late blight appears.")]
    claims = [
        {"section": "do_now", "text": "Remove infected leaves.", "evidence": [1]},
        {"section": "do_now", "text": "Spray mancozeb when late blight appears.", "evidence": [1]},
    ]
    d, c = diag({"Tomato___Late_blight": 0.66, "Tomato___Early_blight": 0.30, "Tomato___healthy": 0.04})
    policy = decide_policy(d, c)
    res = verify_answer(_structured(claims, "shared_only"), chunks, policy, assess_evidence(chunks, [("Tomato", "Late blight")]), "success", nli=FakeNLI())
    assert [r["reason"].split(":")[0] for r in res.removed] == ["chemical_not_allowed"]
    assert res.level == "partly_verified"
    assert "weak_evidence" in res.why and "confidence_not_high" in res.why
    assert "mancozeb" not in res.explanation.lower()


def test_verify_nothing_left_gives_not_enough_evidence():
    chunks = [ch("Late blight text.")]
    claims = [{"section": "do_now", "text": "Spray 10 ml of X.", "evidence": [1]}]
    d, c = diag({"Tomato___Late_blight": 0.93, "Tomato___Early_blight": 0.05, "Tomato___healthy": 0.02})
    res = verify_answer(_structured(claims), chunks, decide_policy(d, c), assess_evidence(chunks, [("Tomato", "Late blight")]), "success", nli=FakeNLI())
    assert res.level == "not_enough_evidence" and "Reliable information" in res.explanation


def test_verify_plain_markdown_without_nli():
    chunks = [ch("Late blight spreads in cool weather.")]
    md = "## What is happening?\nLate blight spreads in cool weather. Apply 4 kg of urea.\n## Important caution\nAsk an expert in 2 days."
    d, c = diag({"Tomato___Late_blight": 0.93, "Tomato___Early_blight": 0.05, "Tomato___healthy": 0.02})
    res = verify_answer(md, chunks, decide_policy(d, c), assess_evidence(chunks, [("Tomato", "Late blight")]), "success", nli=None)
    assert res.removed[0]["reason"] == "number_not_in_source:4"
    assert "Ask an expert in 2 days." in res.explanation  # system/caution sections are not fact-checked
    assert res.level == "partly_verified" and "not_checked_by_nli" in res.why


# ---------------- translation fidelity ----------------
class Echo:
    name = "echo"

    def __init__(self, change=None):
        self.change = change

    def translate(self, texts, source, target):
        out = []
        for t in texts:
            if self.change and target != "en":
                t = t.replace(*self.change)
            out.append(t)
        return out


def test_translation_fidelity_numbers_and_chemicals():
    en = "## Only if confirmed\n- Spray mancozeb at 2.5 g per litre."
    ok = TranslationService(Echo())
    assert check_translation(en, en, ok, "hi").passed
    bad = TranslationService(Echo(change=("2.5", "25")))
    tr = bad.translate_markdown(en, target="hi").text
    res = check_translation(en, tr, bad, "hi")
    assert not res.passed and "number_changed:2.5" in res.reasons
    devanagari = en.replace("2.5", "२.५")
    assert check_translation(en, devanagari, ok, "hi").passed  # Devanagari digits are the same number
    lost = TranslationService(Echo(change=("mancozeb", "दवा")))
    assert any(r.startswith("chemical_lost") for r in check_translation(en, lost.translate_markdown(en, target="hi").text, lost, "hi").reasons)


# ---------------- pipeline integration ----------------
from pipeline_fakes import install, leaf_jpeg_bytes  # noqa: E402
import app.pipeline as pipeline  # noqa: E402


def test_pipeline_ambiguous_passes_candidates_not_one_answer(monkeypatch):
    _, calls = install(monkeypatch, probs={"Tomato___Late_blight": 0.66, "Tomato___Early_blight": 0.30, "Tomato___healthy": 0.04})
    res = pipeline.run_prediction(leaf_jpeg_bytes(), "image/jpeg", "en")
    assert calls["llm_kwargs"]["mode"] == "shared_only"
    assert calls["llm_kwargs"]["candidates"] == [("Tomato", "Late blight"), ("Tomato", "Early blight")]
    assert res.trust.mode == "shared_only"


def test_pipeline_filters_evidence_about_other_diseases(monkeypatch):
    apple = RetrievedChunk(text="Apple scab spots.", relevance_score=0.9, filename="apple_scab.pdf", title="Apple Scab",
                           organization="Purdue University Extension", crop="General", disease="General", page_number=1,
                           source_url="", document_type="guide")
    _, calls = install(monkeypatch, probs={"Tomato___Late_blight": 0.93, "Tomato___Early_blight": 0.05, "Tomato___healthy": 0.02},
                       retrieval=RetrievalResult(status="success", chunks=[apple]))
    res = pipeline.run_prediction(leaf_jpeg_bytes(), "image/jpeg", "en")
    assert res.retrieval_status == "insufficient_evidence"
    assert calls["llm_kwargs"]["evidence_chunks"] == [] and res.sources == []
    assert res.trust.level == "not_enough_evidence"


def test_pipeline_healthy_gives_no_treatment_and_no_health_certificate(monkeypatch):
    _, calls = install(monkeypatch, probs={"Tomato___healthy": 0.95, "Tomato___Late_blight": 0.05})
    res = pipeline.run_prediction(leaf_jpeg_bytes(), "image/jpeg", "en")
    assert calls["llm"] == 0 and calls["retrieve"] == 0
    assert res.retrieval_status == "not_needed_healthy"
    assert "does not certify" in res.explanation


def test_pipeline_removes_invented_dose_from_free_text(monkeypatch):
    install(monkeypatch, probs={"Tomato___Late_blight": 0.93, "Tomato___Early_blight": 0.05, "Tomato___healthy": 0.02},
            explanation="## What is happening?\nLate blight spreads in cool wet weather. Spray 40 ml per pump.\n## Important caution\nAsk an expert.")
    res = pipeline.run_prediction(leaf_jpeg_bytes(), "image/jpeg", "en")
    assert "40 ml" not in res.explanation
    assert res.trust.removed_claims[0]["reason"] == "number_not_in_source:40"
    assert res.sources[0].tier == 3  # the fake chunk's publisher "Org" is unrated


class ShortPremiseNLI:
    """Like real cross-encoders: only 'sees' support in a SHORT premise."""
    name = "short"

    def __init__(self):
        self.premises = []

    def entailment(self, premises, hypothesis):
        self.premises += premises
        h = hypothesis.lower().rstrip(".")
        return [1.0 if len(p) < 120 and h in p.lower() else 0.0 for p in premises]


def test_verify_checks_sentence_windows_fixes_wrong_citations_and_drops_labels():
    long_noise = " ".join(["Figure 6 shows galls on cedar trees in spring."] * 4)
    chunks = [
        ch("FIGURE 7. TELIA EMERGE FROM CEDAR-APPLE RUST GALLS FOLLOWING RAINY WEATHER. " + long_noise, org="University of Kentucky Extension"),
        ch("Plant apple cultivars that are resistant to rust. " + long_noise, org="University of Kentucky Extension"),
    ]
    claims = [
        {"section": "what_it_is", "text": "Cedar apple rust", "evidence": [1]},  # label only -> dropped silently
        {"section": "what_it_is", "text": "Telia emerge from cedar-apple rust galls following rainy weather.", "evidence": [1]},  # CAPS source
        {"section": "do_now", "text": "Plant apple cultivars that are resistant to rust.", "evidence": [1]},  # wrong number -> corrected to [2]
        {"section": "watch_for", "text": "Rust kills the tree within one week.", "evidence": [2]},  # nowhere -> removed
    ]
    d, c = diag({"Apple___Cedar_apple_rust": 0.99, "Apple___healthy": 0.01})
    policy = decide_policy(d, c)
    header = answer_header("full", "Apple", "Cedar apple rust", 0.99, "high", [("Apple", "Cedar apple rust")])
    nli = ShortPremiseNLI()
    res = verify_answer(render_answer(claims, header, mode="full"), chunks, policy,
                        assess_evidence(chunks, [("Apple", "Cedar apple rust")]), "success", nli=nli)
    assert [r["reason"] for r in res.removed] == ["not_supported_by_cited_source"]
    assert res.kept_claims == 2
    assert [c["sources"] for c in res.claims] == [[1], [2]]
    assert all(len(p) <= len(chunks[0].text) for p in nli.premises)
    assert res.explanation.count("Cedar apple rust") == 1  # header only, not repeated as a claim
    assert res.level == "partly_verified"  # one foreign-extension publisher = weak evidence
