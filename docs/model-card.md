# Model card — AgriSight plant disease classifier

## Model

| | |
|---|---|
| Architecture | MobileNetV2 (ImageNet-pretrained), new 38-way linear head; head training then fine-tuning of the last feature blocks |
| Input | RGB 224×224, ImageNet normalisation |
| Output | 38 PlantVillage classes (14 crops, 26 diseases + healthy classes) |
| Version | `1.0.0` (`models/model_config.json`, trained 2026-08-27 on CPU) |
| Training history (from `models/training_metrics.json`) | 1 head epoch + 1 fine-tuning epoch recorded (early stopping) |
| Calibration | Temperature scaling — **mechanism ready, not yet fitted** (`python -m app.calibration.fit`) |
| OOD gate | leaf-colour ratio + energy score — **thresholds not yet fitted** |
| Conformal sets | Split conformal, target 95% — **implemented, not yet fitted** (`python -m app.calibration.fit_all`) |
| Look-Check | Share of Grad-CAM heat on the leaf / lesion — **implemented, threshold not yet fitted**; cannot catch green noise (evaluation.md §11) |

## Data

PlantVillage (Kaggle mirror), 54,305 images, 38 class folders, split
70/15/15 (train/val/test) with seed 42. Lab-style photos: single detached
leaves, plain backgrounds, controlled light. Class sizes range from 152
(`Potato___healthy`) to 5,507 (`Orange___Haunglongbing_(Citrus_greening)`); see
`models/training_metrics.json → dataset_report.per_class_counts`.

## Metrics (real run, `models/evaluation_report.json`, test split n = 8,145)

| Metric | Value |
|---|---|
| Accuracy | 0.9849 |
| Weighted precision | 0.9851 |
| Weighted recall | 0.9849 |
| Weighted F1 | 0.9849 |
| Balanced accuracy | 0.9788 |
| Macro precision / recall / F1 | 0.9793 / 0.9788 / 0.9787 |
| Weakest class (F1) | Corn Cercospora / Gray leaf spot 0.895 (support 71) |

Per-class precision/recall/F1 and the confusion matrix are in the same file.
The v2 build verified that the test split can be reconstructed exactly
(per-class supports match the report for all 38 classes).

**Not measured yet:** calibration error (ECE), OOD false-accept /
false-reject rates, robustness under blur/low light/compression/rotation/
occlusion (`python -m app.evaluation.robustness`), accuracy on real field
photos (PlantDoc or own field set, evaluation.md §13), accuracy against
expert labels, conformal coverage and risk-coverage (§11). None of these are
claimed. All per-class numbers can be browsed on Account → Research.

## Intended use

Decision *support* for identifying likely leaf diseases of the 14 PlantVillage
crops, with the confidence tiers, OOD gate and evidence-grounded explanation.
Always paired with "confirm at the agriculture office".

## Not intended for

- Crops or diseases outside the 38 classes (the model will still output one of
  them — the OOD gate is the mitigation once fitted).
- Whole-plant, fruit, stem, root or field-scale photos.
- Deciding pesticide purchases or doses.

## Known failure modes and risks

1. **Lab-to-field gap.** PlantVillage accuracy (98.5%) should not be expected on
   cluttered field photos (different backgrounds, light, several leaves,
   camera quality). Field accuracy is unmeasured; expect it to be lower.
2. **Spurious features.** A Grad-CAM audit found at least one heat map on a
   background artifact (shadow/mesh) rather than leaf tissue. Grad-CAM shows
   correlation, not correctness.
3. **Overconfidence on non-leaves.** During the v2 build a random green-noise
   image was labelled `Tomato___Tomato_mosaic_virus` with probability 0.861
   ("high") by the uncalibrated model without OOD thresholds (see
   `docs/evaluation.md` §4).
4. **Overconfidence.** Un-calibrated softmax probabilities of fine-tuned CNNs
   are typically overconfident; fit temperature scaling before relying on the
   tiers.
5. **Similar-looking diseases** (e.g. early vs late blight) — symptom questions
   help only where cited question sets exist.
6. **Healthy classes** are only "healthy relative to the diseases in the
   dataset", not a general plant-health certificate.
7. **Written advice depends on the knowledge base.** Trust-first mode only
   lets the LLM state claims that cite a retrieved chunk, and checks each
   claim with NLI (sentence-level premises). The current knowledge base has
   only foreign university-extension documents (no Indian sources), so
   answers are at most "partly verified" for diseases with one publisher. NLI can still miss a subtly wrong
   claim, and the source tiers are assigned from publisher metadata, not by
   reading the document.

## Ethical considerations

Wrong advice can cost a harvest or lead to unnecessary chemical use. The
system therefore refuses to name a disease when unreliable, never recommends
products or doses that are not in cited documents, points to agriculture
offices, and keeps a dataset disclaimer on every response.

---

# Model card — lesion segmentation add-on (optional)

| | |
|---|---|
| Architecture | Served model: U-Net decoder on a MobileNetV2 encoder (ImageNet-pretrained); 1 output channel (lesion vs. not). Also available: attention ResNet U-Net (`--arch attn_resunet`: ResNet-34 encoder, attention gates, channel attention, ASPP bridge, dropout). Serving loads whichever architecture `lesion_seg_config.json` names. |
| Input | RGB, `SEG_IMAGE_SIZE` (default 256×256), ImageNet normalisation |
| Output | Per-pixel lesion probability → mask at threshold `SEG_THRESHOLD` (0.5) |
| Loss | 0.5 × BCE + 0.5 × soft Dice |
| Training | Frozen encoder, then full fine-tune at LR/10; AdamW (weight decay 1e-4 on conv weights), gradient clipping, ReduceLROnPlateau and early stopping on validation Dice; optional L1 penalty and Focal-Tversky loss |
| Status | MobileNetV2 U-Net: **trained** (2026-09-27) on Leaf Disease Kaggle, old 70/15/15 split. Test (n = 88): mean Dice 0.782, micro Dice 0.806, mean IoU 0.663, pixel precision 0.844 / recall 0.772. Small test set; healthy-leaf false alarms not measured. See `docs/segmentation.md` §4. Attention ResNet U-Net: **implemented, not trained yet** — results PENDING (`docs/segmentation-results.md`). |

**Data:** whatever masked dataset is used (for example PlantSeg or the Kaggle
leaf-disease segmentation set). Record its name with `--dataset-name`; it is
saved in the config and in every report.

**Metrics:** from `models/seg_evaluation_report.json` — full table in
`docs/segmentation.md` §4.

**Intended use:** a visual aid showing *where* the damage is, plus a rough
severity estimate. It only runs after a high-confidence, non-healthy
classifier result.

**Known limits:**
- Severity uses a colour-rule leaf outline, so it is an *estimate* and it
  fails on busy backgrounds.
- The model knows "diseased vs. not", not which disease.
- Small and early lesions are the hardest; check the small-lesion Dice
  bucket before trusting it.
- It inherits the crops, cameras and backgrounds of its training set.
- The mild/moderate/severe cut-offs (10 % / 25 %) are placeholders, not
  agronomic standards.
