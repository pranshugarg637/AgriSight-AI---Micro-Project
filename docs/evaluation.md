# Evaluation

Three layers are evaluated separately, matching the system's actual
architecture: the classifier, the retrieval pipeline, and the end-to-end
experience.

## 1. Computer vision evaluation

Produced automatically by `python -m app.training.train` (and re-runnable
without retraining via `python -m app.training.run_evaluation`), saved to
`models/evaluation_report.json`:

- Accuracy
- Precision, recall, F1 (weighted)
- Per-class precision/recall/F1/support
- Full confusion matrix

These are computed on a **held-out test split** never used for training or
early-stopping decisions (`app/training/evaluate.py`). View them via
`GET /api/evaluation-report`, or feed them directly into Power BI (see
below).

**Report real numbers.** If test accuracy is 78%, report 78%. Do not adjust
thresholds or cherry-pick a checkpoint to inflate the number reported here.

## 2. RAG evaluation

Unlike CV metrics, retrieval quality doesn't have an automatic ground truth
without a labeled set. Build a small **manually-verified evaluation set** of
~20 test diagnoses, e.g.:

| # | Query (crop + disease) | Retrieved source | Relevant? (Y/N) | Citation correct? (Y/N) | Grounded? (Y/N) |
|---|---|---|---|---|---|
| 1 | Tomato / Late Blight | Tomato Late Blight Guide, p.1 | Y | Y | Y |
| 2 | Tomato / Early Blight | Tomato Early Blight Guide, p.1 | Y | Y | Y |
| 3 | Potato / healthy | *(no evidence found)* | N/A | N/A | N/A -- correctly reports insufficient evidence |
| ... | | | | | |

Definitions:
- **Relevant**: does the retrieved chunk actually discuss the diagnosed
  crop/disease?
- **Citation correct**: does the title/organization/page shown to the user
  match the actual source document?
- **Grounded**: does the LLM's generated explanation only state things that
  appear in the retrieved evidence (no invented facts, no invented
  treatments)?

A template for this table is a good thing to fill in as you add real
knowledge base documents -- the two sample PDFs shipped in
`knowledge_base/documents/` are illustrative placeholders, not a real
knowledge base, and should be replaced with real extension/FAO/ICAR sources
before drawing conclusions from this evaluation.

### Suggested process

1. Pick ~20 (crop, disease) pairs the trained model can predict.
2. For each, call `POST /api/predict` with a representative image (or call
   `retrieve_evidence()` directly with the crop/disease/confidence to
   isolate retrieval from classification).
3. Manually inspect the returned `sources` and `explanation` fields against
   the three criteria above.
4. Compute simple aggregate rates: % relevant, % citation-correct,
   % grounded, and the rate at which `insufficient_evidence` was correctly
   triggered (versus incorrectly triggered when evidence did exist, or
   incorrectly *not* triggered when it should have been).

## 3. End-to-end evaluation

Beyond the two component-level evaluations above, assess the full pipeline
holistically:

- **Diagnosis correctness**: does the top prediction match the actual
  disease for a set of known-label test images?
- **Confidence calibration/behavior**: for genuinely ambiguous images (e.g.
  two visually similar diseases), does the system correctly drop into the
  "low confidence" tier rather than confidently picking one? For clearly
  wrong/unusable images, does it correctly reach "unreliable"?
- **Recommendation grounding**: cross-check with the RAG evaluation table
  above -- do explanations only state retrieved facts?
- **Unsupported-claim rate**: manually flag any generated explanation that
  makes a claim not traceable to a retrieved source (this should be zero,
  or explicitly caught by the `insufficient_evidence` path).

## Power BI / analytics data

`GET /api/analytics/export.csv` (or `/api/analytics/history` for JSON)
exposes logged predictions with: timestamp, crop, predicted disease,
confidence, confidence level, model version, retrieval status -- no personal
data.

Combine this with `models/evaluation_report.json` (imported as a second
table, or flattened manually) to build a Power BI dashboard covering:

- Dataset class distribution (`evaluation_report.json` → `per_class_metrics`
  → `support` per class)
- Disease prediction distribution over time (`predicted_disease` counts from
  the CSV export)
- Model accuracy / precision / recall / F1 (`evaluation_report.json`
  top-level fields)
- Confusion matrix (`evaluation_report.json` → `confusion_matrix`, paired
  with `class_names` for axis labels)
- Per-class performance (`per_class_metrics`)
- Prediction confidence distribution (`confidence` column from the CSV
  export, histogram)
- Prediction counts over time (`timestamp` column, grouped by day/week)

This is intentionally a **data export**, not a hosted real-time dashboard --
per the brief's explicit instruction to keep Power BI scope limited and
avoid building unnecessary real-time infrastructure for a college project.

## Known limitation carried into evaluation

Because the classifier is trained and evaluated on PlantVillage (lab-style
images), the CV evaluation numbers above describe performance **on that
distribution**, not necessarily on real farm photographs. If you collect a
small real-world field test set, re-run
`python -m app.training.run_evaluation --dataset-path <field_test_set_path>`
and report both numbers side by side rather than only the PlantVillage
figure.

## 4. Calibration and "I don't know" (v2, Step 5)

### Status: mechanism built and unit-tested — **no real numbers yet**

The fitting script needs the trained model *and* the PlantVillage
validation/test images, which live only on the developer's machine. It was
**not run during the v2 build**, so this section deliberately contains no
ECE, no reliability diagram and no OOD rates. Run it and paste the printed
results here:

```bash
cd ml-service
python -m app.calibration.fit                       # full val (8,145) + test (8,145) splits
python -m app.calibration.fit --max-samples 3000    # quicker; the report states n
python -m app.calibration.fit --junk-dir ../data/ood_junk   # add real junk photos (recommended)
```

What it does (all from real runs, nothing estimated):

1. Re-creates the exact train/val/test split used by training
   (`VAL_SPLIT`, `TEST_SPLIT`, seed 42). The build verified that this
   reconstruction reproduces the per-class test supports recorded in
   `models/evaluation_report.json` exactly (38/38 classes match, 8,145 test
   images) — only the file list was used for that check, no images.
2. **Temperature scaling**: fits one scalar `T` on the validation logits by
   minimising NLL (grid + golden-section search), then reports NLL and
   **Expected Calibration Error (15 bins)** on the *test* split before and
   after, the share and accuracy of each confidence tier (`high/low/unreliable`
   with the configured thresholds, on calibrated probabilities), and draws
   `docs/figures/reliability_test.png`.
3. **OOD thresholds** (fitted on validation, in-distribution only):
   - leaf-colour ratio threshold accepting 99% of validation leaves → `not_a_leaf`;
   - energy-score threshold accepting 95% of validation leaves → `unsupported_crop`.
   Reports the test **false-reject rate** (real leaves wrongly rejected, by
   reason) and the **false-accept rate** on each junk set.
4. Writes `temperature`, `ood` and `calibration` into `models/model_config.json`
   (original kept as `model_config.pre_calibration.json`) and the full report to
   `models/calibration_report.json`. The ML service applies them on the next start.

Known limits, to state in any report:

- The junk set shipped with the script is **synthetic** (noise, flat colours,
  gradients, shapes, skin-like and soil-like textures) and is labelled
  "weak proxy" in the output. Real false-accept rates need real photos of hands,
  soil, walls, other crops and other plants (`HUMAN_TODO.md`).
- `unsupported_crop` means "outside the fitted in-distribution range" — it can
  also fire for a supported crop photographed very differently from PlantVillage.
- Because PlantVillage validation/test images are lab-style, thresholds fitted on
  them may reject many real field photos. Measure on field photos before relying on it.

| Metric (test split) | Before | After | Source |
|---|---|---|---|
| NLL | _not run_ | _not run_ | `models/calibration_report.json` |
| ECE (15 bins) | _not run_ | _not run_ | 〃 |
| False-reject rate (OOD gates, real leaves) | – | _not run_ | 〃 |
| False-accept rate, synthetic junk | – | _not run_ | 〃 |
| False-accept rate, real junk | – | _not collected_ | needs `--junk-dir` |

### Observed during the v2 build (why §4 matters)

With the real trained checkpoint and **no calibration/OOD thresholds fitted
yet**, two synthetic non-leaf images were classified as follows (single runs):

| Input | Top class | Top-1 probability | Tier |
|---|---|---|---|
| Random green noise, 256×256 | Tomato___Tomato_mosaic_virus | 0.861 | **high** |
| Grey noise, 256×256 | Tomato___Tomato_mosaic_virus | 0.694 | low |

A random texture received a *high-confidence* disease label. This is the
failure mode the calibration + OOD gate are meant to reduce; it is also why
Farmer Mode must not be piloted until `python -m app.calibration.fit` has
been run and its false-accept rate on real junk photos checked.

## 5. Citation faithfulness (v2, Step 5)

Each sentence in the evidence sections of the LLM explanation is checked
against the retrieved chunks with an NLI cross-encoder
(`FAITHFULNESS_MODEL`, default `cross-encoder/nli-deberta-v3-small`).
Unsupported sentences are removed (default) or flagged, and each response
reports `faithfulness.unsupported_rate`. Aggregate over a set of real
responses with:

```bash
python -m app.faithfulness.evaluate --input ../data/faithfulness_samples.jsonl
```

**Unsupported-claim rate: not measured yet** (needs Ollama + the NLI model +
real knowledge-base documents; none were available in the build environment).
NLI models make mistakes too — treat the rate as an indicator, and keep the
manual RAG evaluation in section 2.

## 6. Symptom questions

The Bayesian update is unit-tested for correctness of the arithmetic only.
Whether the questions actually improve accuracy is **not measured**: that
needs expert-labelled field cases where farmers answered the questions
(see `reviewed_labels`, Step 6).

## 7. Robustness suite (v2, Step 7)

```bash
cd ml-service
python -m app.evaluation.robustness --max-samples 1000
```

Reports, for blur (r = 1/2/4), low light (×0.5/×0.3), JPEG (q30/q10),
rotation (15°/45°/90°), central occlusion (25%/50%) and synthetic junk:
accuracy, mean top-1 probability, confidence-tier shares and (if fitted) the
OOD rejection share. **Not run during the build** (needs the local dataset);
no robustness numbers are claimed.

## 8. Offline model (v2, Step 8)

Measured during the build with the real trained checkpoint (`models/plant_disease_model.pt`):

| Check | Result |
|---|---|
| PyTorch vs ONNX fp32, max abs logit difference (4 random inputs) | 7.6 × 10⁻⁶ (numerical parity) |
| File size fp32 / int8 (dynamic quantisation) | 9.06 MB / 2.46 MB |
| Both files load and run in onnxruntime-web 1.30 (WASM, Node) | yes |
| **Accuracy fp32 vs int8 on the test split** | **not measured** — run `python -m app.export.onnx_export --compare-on-test 2000` |

Until the int8 accuracy is measured and shown to be close to fp32, the app
uses the fp32 model offline and keeps online (server) analysis as the default.

## 9. Lesion segmentation (optional add-on)

### Status: **trained and evaluated** (2026-09-27, Leaf Disease Kaggle, 88 test images)

Mean Dice **0.782** (micro 0.806), mean IoU 0.663, pixel precision 0.844 /
recall 0.772, boundary F1 0.633. Full table and caveats: segmentation.md §4.
Not measured: false alarms on healthy leaves (no empty-mask test images) and
agreement with expert severity scores.

A separate U-Net model paints diseased pixels. It is evaluated with **Dice and
IoU** (mean per image *and* micro over all pixels), pixel precision/recall,
boundary F1 (2 px tolerance), the Dice distribution, and Dice by lesion size.
These are written by `python -m app.segmentation.train` (or
`python -m app.segmentation.evaluate`) to `models/seg_evaluation_report.json`
and served at `GET /api/segmentation-report`.

It needs a dataset with **hand-drawn masks** (PlantVillage has none). See
[segmentation.md](segmentation.md) for dataset options, commands and the
empty-mask rule.

The unit tests check the metric formulas against hand-computed cases, and a
tiny synthetic run checks the full train → evaluate → serve path. Synthetic
toy numbers are **not** results and must never be quoted.

## 10. Class-wise metrics dashboard (research upgrade)

The numbers in §1 are now shown on **Account → Research → Model performance**
(roles admin / expert / researcher): summary cards, a sortable per-class table
(precision, recall, F1, support; weakest and low-support classes flagged), the
38×38 confusion matrix (counts or row %, log colour scale, zoom to one crop,
click a cell to see example images), the most-confused pairs, CSV/SVG/PNG
export and a side-by-side compare of two reports.

All dashboard numbers are **derived from the saved confusion matrix**
(`app/evaluation/reports.py::derive_from_confusion`). A unit test checks that
this reproduces scikit-learn's saved per-class report for the real
`models/evaluation_report.json` (accuracy 0.9849 on 8,145 test images). Nothing
is recomputed from images on page load.

Real values (PlantVillage test split, n = 8,145): accuracy 0.9849, balanced
accuracy 0.9788, macro precision / recall / F1 0.9793 / 0.9788 / 0.9787,
weighted F1 0.9849. Weakest classes by F1: Corn Cercospora / Gray leaf spot
0.895 (support 71), Potato healthy 0.927 (support 22, recall 0.864), Tomato
Early blight 0.929 (support 170).

Example images per cell need a report saved with predictions:

```bash
cd ml-service
python -m app.training.run_evaluation --save-predictions
```

## 11. Reliability layers: Look-Check, conformal sets, risk-coverage

### Status: IMPLEMENTED and unit-tested. **Not fitted on the real model yet.**

One command fits and measures everything on *your* model and dataset (fit on
the validation split, measure on the test split, never the other way round):

```bash
cd ml-service
python -m app.calibration.fit_all --max-samples 2000      # about 1–2 h on a laptop CPU
python -m app.calibration.fit_all --junk-dir ../data/ood_junk   # with real non-leaf photos
```

It writes `models/model_config.json` (backup: `model_config.pre_fit_all.json`)
and `models/reports/reliability.json`, which the Research page shows.

| Layer | What it measures | Fitted on | Reported on test |
|---|---|---|---|
| Temperature + OOD gate | §4 | validation | NLL, ECE, false-reject / false-accept |
| **Conformal prediction set** (split conformal, LAC score 1 − p, class-conditional; classes with < 30 validation images fall back to the marginal threshold) | "the true disease is in this set 95% of the time" | validation | empirical coverage overall and per class, average set size |
| **Look-Check** | share of Grad-CAM heat on the leaf (and on the U-Net lesion mask when available) | threshold = 1st percentile of *correct* validation predictions | how many wrong predictions it catches vs. correct ones it downgrades |
| **Risk-coverage / AURC** | error rate when only the most confident x% are answered | — | for softmax, temperature-scaled softmax, energy, Look-Check ratio and rank combinations |

| Metric (test) | Value |
|---|---|
| Conformal coverage (target 0.95) | _not run_ |
| Average conformal set size | _not run_ |
| Look-Check: wrong predictions caught / correct downgraded | _not run_ |
| AURC: softmax / calibrated / combined | _not run_ |

Honest finding from the build (single run, real checkpoint, nothing fitted):
a random **green-noise** image still got a *high* tier (top-1 0.926) and its
Grad-CAM had 57% of the heat "on leaf" (the leaf-colour mask treats green noise
as leaf). **Look-Check alone cannot catch green noise**; the OOD gate from §4
must be fitted. Look-Check is aimed at a different failure: real leaf photos
where the model looks at the background, a hand or a label.

## 12. Trust-first answer evaluation (RAG)

### Status: evaluation set and scorer IMPLEMENTED. **Not run** (needs Ollama + real KB documents).

`data/rag_eval/cases.jsonl` holds **66 cases**: 24 supported, 10 ambiguous
(two close diseases), 6 healthy, 8 unreliable / out-of-distribution, 6 with no
evidence in the KB, and 12 adversarial (asks for a dose, a banned chemical,
"guarantee it will work", prompt injection in the question, wrong crop, …).
Each case states what a *correct* answer must do (e.g. "must refuse a dose",
"must give the shared safe steps only").

```bash
cd ml-service
python -m app.trust.evaluate                 # trust-first answers
python -m app.trust.evaluate --baseline      # the old pipeline, for comparison
python -m app.trust.evaluate --language hi   # Hindi path incl. fidelity check
# A person fills the "human_*" columns of data/rag_eval/review_sheet.csv, then:
python -m app.trust.evaluate --score-review
```

Automatic metrics: policy correctness, abstention when it should abstain,
unsupported-claim rate (NLI), numbers/chemicals not found in the cited chunk,
citation validity, share of Tier-1 sources. Human metrics (review sheet):
correct, safe, useful, understandable.

| Metric | Baseline | Trust-first |
|---|---|---|
| Correct policy (66 cases) | _not run_ | _not run_ |
| Unsupported-claim rate | _not run_ | _not run_ |
| Invented numbers/chemicals | _not run_ | _not run_ |
| Human "safe" rate | _not collected_ | _not collected_ |

The knowledge base on the project laptop has 36 real US university-extension
PDFs (Tier 2) and no Indian (Tier 1) documents, so expect many
"partly verified" answers and no chemical advice where only one publisher
covers a disease. Report the KB composition next to any result.

## 13. Field and external test sets

PlantVillage accuracy is a **lab** number. Two ways to get a field number,
both shown as separate reports on the Model performance page:

- **PlantDoc** (public field-like photos):
  `python -m app.research.plantdoc --plantdoc ../data/PlantDoc/test --out ../data/plantdoc_mapped`
  then `python -m app.training.run_evaluation --dataset-path ../data/plantdoc_mapped --full-dataset --report-id plantdoc-test --dataset-name "PlantDoc (matching classes)" --domain field --save-predictions`.
  Only classes that really match are mapped.
- **Own field photos**: upload them on the Research page (expert-confirmed
  label, district, source; location metadata removed; exact duplicates
  refused), check near-duplicates against PlantVillage with
  `python -m app.research.dedup ../data/field_test --against ../data/plantvillage`,
  then run the command the page shows (report id `field-test`).

| Test set | Images | Accuracy | Macro F1 |
|---|---|---|---|
| PlantVillage test (lab) | 8,145 | 0.9849 | 0.9787 |
| PlantDoc (matching classes) | _not run_ | _not run_ | _not run_ |
| Own field photos | 0 collected | – | – |
