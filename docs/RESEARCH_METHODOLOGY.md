# Research methodology

This document describes the research additions made in the October 2026
upgrade, what question each one answers, how it is evaluated, and what is
still missing. Every component has one of these statuses:

| Status | Meaning |
|---|---|
| IMPLEMENTED | Code exists and has automated tests |
| TRAINED | Fitted / trained on real data on the project machine |
| VALIDATED | Evaluated on held-out real data, numbers recorded in `docs/evaluation.md` |
| PRODUCTION-READY | Validated, reviewed by a domain expert, safe defaults |
| BLOCKED | Cannot proceed without data or people that do not exist yet (named exactly) |

No component is PRODUCTION-READY. See `docs/PROGRESS.md` for the current
status table.

---

## 1. Problem and contributions

A leaf-image classifier that reaches 98.5% on PlantVillage is not, on its own,
a trustworthy assistant for a farmer: (a) the lab number does not transfer to
field photos, (b) the network is confidently wrong on inputs it has never seen,
and (c) an LLM that writes advice can invent doses and chemicals. The upgrade
treats the system as a **chain of reliability checks**, each measurable:

1. **Trust-first answer generation** — the diagnosis decides how much may be
   said; every claim must cite evidence and is verified (§2).
2. **Look-Check** — does the model's attention fall on the leaf and lesion? (§3)
3. **Conformal prediction sets** and **risk-coverage** — a calibrated "it is
   one of these" instead of one over-confident label (§4).
4. **Class-wise evaluation dashboard** and **field test sets** — honest,
   per-class, per-domain numbers (§6).
5. Research modules prepared but **BLOCKED by data**: active learning,
   AgriFusion-R multimodal fusion, progression, outbreak, multi-label (§5, §7).

---

## 2. Trust-first answers (IMPLEMENTED; not yet evaluated end-to-end)

Code: `ml-service/app/trust/`, `services/llm_service.py`, `pipeline.py`.

**Step 1 — Diagnosis-controlled policy** (`policy.py`):

| Mode | When | What the LLM may say |
|---|---|---|
| `full` | confidence tier *high*, conformal set of size 1 (when fitted), Look-Check not downgraded | disease-specific, evidence-backed advice |
| `shared_only` | tier *low*, or conformal set > 1, or Look-Check downgraded | only steps the sources give for **every** candidate, plus how to tell them apart; no chemicals. The LLM never sees a single "answer" |
| `none` | unreliable / OOD / not a leaf | nothing; the pipeline stops before the LLM |
| `healthy` | confident healthy class | no treatment; explicitly *not* a general health certificate |

**Step 2 — Evidence selection** (`sources.py`): retrieved chunks must match
the crop and disease of the candidates. Sources get a tier from publisher
metadata: Tier 1 Indian authority, Tier 2 foreign extension / FAO, Tier 3
other or placeholder. Disease-specific advice needs **strong** evidence: one
Tier-1 chunk, or Tier-2 chunks from ≥ `TRUST_MIN_TIER2_SOURCES` (default 2)
independent publishers. Tier-3 never counts as support.

**Step 3 — Structured generation**: the LLM (Ollama, JSON mode) returns a
list of claims, each with the ids of the evidence chunks it relies on; the
server renders the five fixed headings. A claim without a valid evidence id
is dropped.

**Step 4 — Verification** (`guard.py`, `verify.py`): every number and
pesticide-like name must appear in the chunks the claim cites; each claim is
checked for entailment with the NLI cross-encoder against its cited chunks,
split into single sentences and sentence pairs (cross-encoders judge short
premises far better than an 800-character chunk; ALL-CAPS figure captions
are lower-cased first). If the small LLM cited the wrong passage number but
another retrieved passage entails the claim, the citation is corrected
(`citation_corrected`) instead of deleting a true statement; bare labels
("Cedar apple rust") and repeats are dropped; disagreements between sources are stated. If too little
survives, a short "not enough verified information — ask the KVK / Kisan Call
Centre" answer replaces the LLM text.

**Step 5 — Trust level** shown to the user: `verified` (strong evidence, NLI
ran, no source conflict), `partly_verified`, `not_enough_evidence`.

**Step 6 — Translation fidelity** (`fidelity.py`): the Hindi answer is
back-translated; numbers, chemical names and (with NLI) sentence meaning must
survive, otherwise the English answer is shown with a warning.

**Follow-up questions** go through the same steps (`followup.py`).

**Evaluation protocol** (`app/trust/evaluate.py`, `data/rag_eval/cases.jsonl`,
66 cases in 6 categories): compare the old pipeline (`--baseline`) with the
trust-first one on policy correctness, abstention, unsupported-claim rate,
invented numbers/chemicals, citation validity and Tier-1 share; plus a blind
human review sheet (correct / safe / useful / understandable), ideally by an
agronomist. **Hypothesis:** trust-first lowers invented numbers/chemicals and
unsupported claims to near zero at the cost of more abstentions; the
abstention rate falls as the knowledge base improves. Not yet run (needs
Ollama and real documents).

**Limits.** NLI models make mistakes on domain text; tiers come from metadata,
not reading; the chemical list is a safety net, not a registry; back-translation
pass ≠ correct Hindi.

---

## 3. Look-Check (IMPLEMENTED; threshold not yet fitted)

Code: `app/inference/lookcheck.py`, `calibration/fit_all.py`.

Question: *is the model looking at the right thing?* For each prediction:

- `on_leaf_ratio` = share of positive Grad-CAM mass inside a leaf mask
  (colour-based, `estimate_leaf_mask`);
- `on_lesion_ratio` = share inside the U-Net lesion mask, when the
  segmentation model ran.

The threshold is the 1st percentile of `on_leaf_ratio` over **correct**
validation predictions, so at most ~1% of correct predictions are affected.
If a prediction falls below it, the tier is downgraded **one step** and the
policy becomes `shared_only`. Before fitting, the ratio is reported but never
changes anything.

Evaluation: on the test split, how many wrong predictions it catches versus
correct ones it downgrades, and its AURC as a selective-prediction score (§4).

**Known negative result (build, one run):** random green noise got top-1
0.926 with `on_leaf_ratio` 0.568 — the colour-based leaf mask accepts green
noise, so Look-Check does not catch it. The OOD gate is the defence there.
Look-Check targets real leaf photos where the model attends to background,
fingers, shadows or labels (the Grad-CAM audit found such a case).

---

## 4. Conformal prediction sets and risk-coverage (IMPLEMENTED; not yet fitted)

Code: `app/calibration/conformal.py`, `risk_coverage.py`, `fit_all.py`.

**Split conformal, LAC score** s = 1 − p(true class) on temperature-scaled
probabilities, fitted on the validation split for target coverage 1 − α
(α = 0.05). **Class-conditional** thresholds where a class has ≥ 30
validation images, otherwise the marginal threshold. The prediction set
contains every class whose score is under its threshold. Guarantee (under
exchangeability with the calibration data, i.e. lab-style images): the true
class is in the set ≈ 95% of the time. This guarantee **does not transfer**
to field photos; measuring coverage on the field set is part of the study.

Use in the product: set size 1 → normal; set size > 1 → `shared_only`
answers listing the candidates and symptom questions to tell them apart.

**Risk-coverage**: sort test predictions by a confidence score, plot error
rate versus fraction answered, report AURC for softmax, temperature-scaled
softmax, negative energy, Look-Check ratio and rank combinations. This tells
which signal should decide when the app says "I am not sure".

---

## 5. Active learning (IMPLEMENTED; experiment BLOCKED)

Code: `app/research/active_learning.py`; data from `npm run export-reviewed`.

Question: how many expert labels on field scans are needed to reach a target
field accuracy, and which selection strategy gets there fastest? Strategies:
least-confidence, margin, entropy, k-center diversity on embeddings, random
baseline. Protocol: simulate rounds on expert-reviewed scans (pool = reviewed
scans, oracle = expert label), fine-tune, evaluate on the held-out field test
set, plot accuracy vs. number of labels, 3+ seeds. **Blocked** until a few
hundred expert-reviewed field scans exist.

---

## 6. Honest evaluation: class-wise dashboard, field sets, leakage

- All per-class precision/recall/F1/support and the confusion matrix are
  derived from the saved confusion matrix and shown on the Research page; a
  test proves they equal scikit-learn's report for the real model.
- Lab result (PlantVillage test, n = 8,145): accuracy 0.9849, macro F1 0.9787.
- **Field / external sets** are separate reports: PlantDoc mapped to matching
  classes only (`app/research/plantdoc.py`), and the project's own field set
  uploaded through the app with expert-confirmed labels, location metadata
  stripped and exact duplicates refused.
- **Leakage control**: `app/research/dedup.py` (difference hash) finds
  near-duplicates between field photos and PlantVillage, and inside a set.
- Reporting rule: always state the domain (lab / field) and n next to a number.

---

## 7. Research modules BLOCKED by data (architecture IMPLEMENTED)

| Module | Question | Architecture | What is missing |
|---|---|---|---|
| **AgriFusion-R** (`research/fusion.py`, `train_fusion.py`) | Do symptoms, weather, crop stage and history improve field accuracy over the image alone — and can a reliability gate decide how much to trust each? | Per-modality encoders; missing modalities **masked**, not zero-filled; concat vs. attention vs. reliability-gated fusion; modality dropout; per-prediction gate weights | ≥ 500 real cases with photo + symptom answers + 7-day weather + crop stage, expert-verified |
| **Progression** (`research/temporal.py`) | Can severity in 7 days be predicted from repeated scans? | last-value, linear trend, small GRU with interval output | ≥ 50 plots with 4+ scans each |
| **Outbreak** (`research/outbreak.py`) | Can past weather predict outbreaks better than the cited rules? | feature builder; rule baseline vs RF / GBM / LSTM; AUROC, Brier | ≥ 300 historical outbreak observations |
| **Multi-label** (`research/multilabel.py`) | Can mixed infections be detected? | sigmoid head per condition, micro/macro F1, mAP | ≥ 300 expert multi-label annotations |
| **Deep ensemble** (`research/ensemble.py`) | Is ensemble disagreement a better uncertainty signal? | N independently seeded members | only CPU time |

Each training script calls `app.research.requirements.require()` and exits
with "BLOCKED … Nothing was trained and no data was invented" until the data
exists. **Synthetic or invented records must not be used to unblock them.**

---

## 8. Threats to validity

- PlantVillage val/test are lab images; every fitted threshold (temperature,
  OOD, conformal, Look-Check) is fitted on lab data and may behave
  differently on field photos.
- The RAG evaluation set was written by the developer; an independent
  agronomist should review the "expected behaviour" of each case.
- Single model, single training run; no confidence intervals across seeds yet.
- Small segmentation test set (88 images, one dataset, no healthy leaves).
- No real-phone or farmer user study has been done.
