# Lesion segmentation + Dice / IoU (optional add-on)

AgriSight's main model is a **classifier**: it looks at the whole photo and
names one disease. This add-on is a second, separate model that does
**segmentation**: it paints every pixel it thinks is diseased. From that
painting we get:

- a red overlay of the diseased spots (shown next to Grad-CAM in the UI)
- an **estimated severity**, the share of the leaf that looks affected
  (mild < 10 %, moderate 10–25 %, severe > 25 %; the cut-offs are set in `.env`)
- a proper **Dice / IoU** evaluation of how well the painting matches an
  expert's painting

The add-on is **off until you train it**. If `models/lesion_seg_model.pt` does
not exist, every response simply says `segmentation_status:
"model_not_available"` and the rest of the app works exactly as before. The
classifier's training, weights, calibration and behaviour are not touched.

## Classification vs. segmentation

| | Classifier (existing) | Segmentation (this add-on) |
|---|---|---|
| Question it answers | *Which* disease is this? | *Where* on the leaf is the disease? |
| Output | one label + confidence | one yes/no per pixel (a mask) |
| Training labels | folder name per image | a hand-drawn mask per image |
| Metrics | accuracy, precision, recall, F1 | **Dice, IoU**, pixel precision/recall, boundary F1 |
| Grad-CAM? | shows where the classifier *looked*; this is not a mask | n/a, it outputs the mask directly |

## Dice and IoU in simple words

An expert paints the diseased spots red (ground truth **B**), and the model
paints what it thinks is diseased (prediction **A**).

```
Dice = 2·|A ∩ B| / (|A| + |B|)  =  2·TP / (2·TP + FP + FN)
IoU  =   |A ∩ B| / |A ∪ B|      =    TP / (TP + FP + FN)
```

- **TP** (true positive): pixels both painted.
- **FP** (false positive): pixels the model painted but the expert didn't (too much paint).
- **FN** (false negative): pixels the expert painted but the model missed (too little paint).

1.0 means a perfect match and 0.0 means no overlap. IoU is stricter and is
always ≤ Dice (Dice = 2·IoU / (1 + IoU)).

**Why not accuracy?** If a lesion covers 3 % of the photo, a model that paints
nothing is still "97 % accurate". Dice ignores the easy background pixels and
only scores the diseased area.

**Empty masks** (a rule we chose, implemented in `app/segmentation/metrics.py`):
if both masks are empty the score is 1.0 (the model correctly found no
lesion); if exactly one is empty the score is 0.0.

**Two ways to average** (both are reported):
- *mean* Dice: the average of each image's Dice. Every photo counts equally,
  so photos with tiny lesions pull it down.
- *micro* Dice: pixels summed over the whole test set, then one Dice. Big
  lesions dominate it.

The report also gives Dice **by lesion size** (small < 5 % of the image, medium
5–20 %, large > 20 %), because small lesions are the hard case, plus pixel
precision/recall and **boundary F1**, which scores how well the lesion edges
line up, allowing 2 px of slack.

## 1. Get a dataset that has masks

PlantVillage (the classifier's dataset) has **no masks**, so it cannot be used
here. Download a dataset with hand-drawn lesion masks. The two below were
checked on 2026-09-27; confirm the licence yourself before using either in
anything public.

| Dataset | What it is | Masks | Licence | Checked from |
|---|---|---|---|---|
| **PlantSeg** (Wei et al.) | Real field ("in-the-wild") photos, 115 diseases across many crops. The *Scientific Data* paper says 7,774 diseased images (70/10/20 split); the GitHub README says "11,400+ images", so the count depends on the version. | Paper: grayscale PNG in an `annotations` folder, one class number per disease (0 = background). Zenodo v3 page: COCO-format JSON. **Check which version you download.** | **Unclear:** Zenodo v3 page says CC BY 4.0, the paper says CC BY-NC 4.0 (non-commercial). Treat it as non-commercial to be safe. | [paper](https://www.nature.com/articles/s41597-025-06513-4), [GitHub](https://github.com/tqwei05/PlantSeg), [Zenodo (paper's DOI)](https://doi.org/10.5281/zenodo.17719108), [Zenodo v3](https://zenodo.org/records/14935094) |
| **Leaf disease segmentation dataset** (Kaggle, `fakhrealam9537`) | Small set of diseased-leaf photos, with original and augmented copies. A re-split copy (`sovitrath`) has 498 train + 90 valid images. | Colour masks: diseased pixels are red `(128, 0, 0)` on black. Folders `orig_data/` and `aug_data/`, each with `train_images`, `train_masks`, `valid_images`, `valid_masks`. | **Not stated** on the pages we could read; check the Kaggle page. | [Kaggle](https://www.kaggle.com/datasets/fakhrealam9537/leaf-disease-segmentation-dataset), [description](https://debuggercafe.com/leaf-disease-segmentation-using-pytorch-deeplabv3/) |

We could not verify the exact current file counts inside each download, or
whether Kaggle mask filenames match their image filenames exactly. The
`prepare` step below tells you how many pairs it matched.

**Both mask styles work.** A single-channel class-number mask becomes
"any disease vs. background", and an RGB mask counts any non-black pixel as
lesion. **Never make masks from Grad-CAM or colour thresholds**; they would
not be ground truth, and the Dice score would be meaningless.

For the Kaggle set, use only `orig_data` for the **test** split. The
augmented copies are variations of the same leaves, so if they land in both
train and test, the test score becomes too optimistic.

## 2. Put the files in place

The trainer expects:

```
data/segmentation/
  images/   leaf_001.jpg, leaf_002.jpg, ...
  masks/    leaf_001.png, leaf_002.png, ...     (same names, mask as PNG)
```

A helper copies (never moves) pairs from the downloaded folders into that
layout, matching image and mask by file name:

```bash
cd ml-service
# PlantSeg (grayscale PNG masks), first 800 pairs for a quick laptop run:
python -m app.segmentation.prepare --images D:/downloads/plantseg/images --masks D:/downloads/plantseg/annotations --limit 800
# Kaggle set, original (non-augmented) images only:
python -m app.segmentation.prepare --images D:/downloads/leafseg/orig_data/train_images D:/downloads/leafseg/orig_data/valid_images --masks D:/downloads/leafseg/orig_data/train_masks D:/downloads/leafseg/orig_data/valid_masks
```

It prints how many pairs it copied and how many files had no partner.

## 3. Train and evaluate

```bash
cd ml-service
python -m app.segmentation.train --dataset-name "PlantSeg (800-image subset)"
```

- Phase 1 trains the U-Net decoder with the encoder frozen; phase 2
  fine-tunes everything at LR/10. Both use AdamW, ReduceLROnPlateau and
  early stopping on **validation Dice**.
- `--arch unet_mobilenetv2` (default, the original model) or
  `--arch attn_resunet` (the attention ResNet U-Net, see §5).
- Split: **80/10/10** with seed 42, from `SEG_VAL_SPLIT` / `SEG_TEST_SPLIT`
  (the classifier keeps its own `VAL_SPLIT` / `TEST_SPLIT`). The split is
  duplicate-aware and saved to `models/seg_split_manifest.json`; see §5.3.
  (Models trained before v3, including the result in §4, used 70/15/15
  without the duplicate grouping.)
- CPU is fine: defaults are 256 px and batch 8 (about 8 GB RAM). If you run
  out of memory, add `--batch-size 4` or `--image-size 192`.
- The first run downloads the ImageNet MobileNetV2 weights (about 14 MB).
  `--no-pretrained` skips the download but gives much worse results.
- `--num-workers 0` is the default because it is the safe choice on Windows.

It writes:

| File | Contents |
|---|---|
| `models/lesion_seg_model.pt` | trained weights |
| `models/lesion_seg_config.json` | architecture variant + its settings, encoder, parameter count, image size, threshold, version, dataset name, seed, split sizes, all training hyperparameters |
| `models/seg_training_metrics.json` | per-epoch train loss, L1 term, val loss, val Dice, val IoU, learning rate |
| `models/seg_evaluation_report.json` | **test-set** Dice/IoU (mean + micro), precision, recall, boundary F1, Dice distribution, Dice by lesion size, worst 5 images, per-image Dice |
| `models/seg_split_manifest.json` | the exact image names in train / val / test |
| `models/seg_dataset_audit.json` | exact and near-duplicate images found before splitting |

Re-run only the evaluation, for example with a different threshold:

```bash
python -m app.segmentation.evaluate --threshold 0.4
```

Then restart the ML service. `GET /api/model-status` should show
`"seg_model_loaded": true`.

## 4. Results

Real run, copied from `models/seg_evaluation_report.json` (evaluated
2026-09-27, model version 1.0.0, threshold 0.5, 256×256). One run; nothing
was picked from several runs.

| Metric | Value |
|---|---|
| Dataset / subset | Leaf Disease Kaggle (test split) |
| Test images | 88 |
| Dice (mean per image) | 0.782 |
| Dice (micro, all pixels) | 0.806 |
| IoU (mean per image) | 0.663 (micro 0.675) |
| Pixel precision / recall | 0.844 / 0.772 |
| Boundary F1 (2 px) | 0.633 |
| Dice: small / medium / large lesions | 0.724 (n=18) / 0.797 (n=45) / 0.796 (n=25) |
| Dice spread | min 0.218 · median 0.833 · max 0.950 |

Caveats: 88 test images is small; the dataset is one source with simple
backgrounds; there were no empty-mask test images, so false alarms on healthy
leaves are **not** measured here. The severity % shown to farmers has not
been checked against expert severity scores.

This result used the old 70/15/15 split without duplicate grouping. The v3
duplicate audit found 5 near-duplicate image pairs in this dataset, so the
number above is not directly comparable with anything trained on the new
80/10/10 split. Retrain the baseline on the new split for comparisons (the
ablation in §5.4 does this as variant A).

## 5. Attention ResNet U-Net (`--arch attn_resunet`)

An improved design for this add-on: a ResNet encoder, attention gates on the
skip connections, channel attention at the deepest level and a
pyramid-pooling bridge. Code: `ml-service/app/segmentation/attention_resunet.py`.

> **Status: implemented and tested, not trained yet.** No Dice number for it
> exists until you run the commands below. See `docs/segmentation-results.md`.

### 5.1 Architecture

```
leaf image (256x256)
  │
  ├─ stem    conv1+BN+ReLU         stride 2    64 ch ───────────────[A]──┐
  ├─ layer1  (after max-pool)      stride 4    64 ch ─────────[A]──┐     │
  ├─ layer2                        stride 8   128 ch ───[A]──┐     │     │
  ├─ layer3                        stride 16  256 ch ─[A]─┐  │     │     │
  └─ layer4                        stride 32  512 ch      │  │     │     │
        │                                                 │  │     │     │
       [CA] channel attention (avg+max pool → MLP → σ)    │  │     │     │
        │                                                 │  │     │     │
     [ASPP] 1x1 + three 3x3 atrous (6,12,18) + image pool │  │     │     │
        │                                                 ▼  │     │     │
        └──────────────────────────────────────────────► D4 ─┼─► D3 ┼─► D2 ┼─► D1 → upsample → 1x1 conv → lesion logit
                                                             ▼     ▼     ▼
   [A] = attention gate: α = σ(ψ(ReLU(W_x·skip + W_g·gate))), skip × α, gate = decoder level below
    D  = upsample → concat gated skip → (conv-BN-ReLU)x2 → Dropout2d
```

Channel counts are for ResNet-34 (`--encoder resnet34`, default). ResNet-18
and ResNet-50 are also supported. (The design note said "ResNet 32"; there is
no ImageNet ResNet-32 in torchvision, and ResNet-34 is the standard U-Net
encoder.) ResNet-34 version: about 28.1 M parameters, compared with 2.6 M for
the MobileNetV2 U-Net.

Switches (used by the ablation): `--no-attention-gates`,
`--no-channel-attention`, `--spatial-attention` (adds the CBAM spatial
branch), `--no-aspp` (plain conv bottleneck), `--aspp-rates 1,2,4`. At
stride 32 a 256 px image is only 8x8, so large ASPP rates mostly see
padding; pick the rates by **validation** Dice (ablation variants E vs I).

### 5.2 Overfitting control

| Setting | Default | Flag / `.env` |
|---|---|---|
| Dropout2d after each decoder block | 0.2 | `--decoder-dropout` / `SEG_DECODER_DROPOUT` |
| Dropout2d before the output conv | 0.1 | `--head-dropout` / `SEG_HEAD_DROPOUT` |
| Dropout in the ASPP projection | 0.3 | `--aspp-dropout` / `SEG_ASPP_DROPOUT` |
| L2-style decoupled weight decay (AdamW), conv/linear weights only, not BN or bias | 1e-4 | `--weight-decay` / `SEG_WEIGHT_DECAY` |
| Explicit L1 penalty λ·Σ\|w\| on conv weights, logged separately | 0 (off) | `--l1` / `SEG_L1_LAMBDA` |
| Gradient-norm clipping | 1.0 | `--grad-clip` / `SEG_GRAD_CLIP` |
| LR schedule | ReduceLROnPlateau on val Dice (×0.5, patience 2) | |
| Early stopping | val Dice, patience 4 | `--patience` |

Weight decay, clipping and the scheduler apply to both architectures; the
dropout settings only exist in `attn_resunet`. Optional loss for small
lesions: `--loss bce_focal_tversky` (0.5 BCE + 0.5 Focal Tversky, α 0.7,
β 0.3, γ 0.75).

### 5.3 Split, duplicates and the manifest

Before splitting, every image is checked for exact copies (SHA-256) and
near-copies: two images count as the same photo if their 32x32 grey
thumbnails differ by at most 1 grey level on average (`--near-threshold`).
Duplicate groups always stay in one split. On the Leaf Disease Kaggle set
this finds 5 near-duplicate pairs (00066/00116, 00080/00306, 00009/00136,
00011/00331, 00153/00279); the next-closest pair differs by about 19 grey
levels, so the cut-off is clear. Flipped or rotated copies are not detected.

The split is saved to `models/seg_split_manifest.json`. Every later run
(attention model, baseline, ablation, `evaluate.py`, `visualize.py`) reuses
it. A run with different split settings is **refused** unless you pass
`--overwrite-split`, so models are always compared on the same test images.
Augmentation is applied to the training split only.

### 5.4 Commands

```bash
cd ml-service
# 1) the attention model (writes to the serving paths in models/; the current model and its
#    reports are first copied to models/seg_backup_<time>/, so the original U-Net is kept)
python -m app.segmentation.train --arch attn_resunet --encoder resnet34 --dataset-name "Leaf Disease Kaggle" \
  --epochs 15 --fine-tune-epochs 15 --batch-size 8 --image-size 256

# 2) the ablation: variants A-I x seeds 42,43,44 on the same split (resumable)
python -m app.segmentation.run_ablation --seeds 42,43,44 --epochs 15 --fine-tune-epochs 15 --dataset-name "Leaf Disease Kaggle"

# 3) false alarms on healthy leaves: only the *___healthy class folders are used
python -m app.segmentation.evaluate --healthy-dir ../data/plantvillage --max-healthy 1000

# 4) attention-map figures for the paper
python -m app.segmentation.visualize --n 8 --pick random
```

Train on a GPU. The first run downloads ImageNet ResNet-34 weights (about
83 MB). The ablation trains 9 variants × 3 seeds = 27 models.

**Google Colab / Kaggle:**

1. Upload the repo (or `git clone` it) and `data/segmentation/` (images + masks).
2. Runtime → Change runtime type → GPU.
3. `pip install -r ml-service/requirements.txt`
4. `cd ml-service` and run the commands above. Use `--num-workers 2` on Linux.
5. If the session stops, run the same `run_ablation` command again: finished
   runs are loaded, not retrained.
6. Download `models/` (the `ablation/` folder, `seg_ablation_results.*`,
   `seg_split_manifest.json`, `seg_dataset_audit.json`, `figures/`) back into
   the project.

`run_ablation` writes `models/seg_ablation_results.{json,csv,md}`: mean ± std
over seeds for every metric, bootstrap 95% CIs over test images, CPU/GPU
time per image, parameters and peak GPU memory, plus paired comparisons
(Wilcoxon signed-rank + bootstrap CI of the mean Dice difference).
**E vs A is the only confirmatory comparison**; all others are exploratory.
Choose settings by `val_best_mean_dice`, never by test numbers.

### 5.5 Healthy-leaf check

`evaluate.py --healthy-dir` runs the model on leaves with no lesions (ground
truth = empty mask) and writes `models/seg_healthy_report.json`: the share
of healthy leaves with any predicted lesion pixel, the mean predicted lesion
area, and the severity band the app would have shown. A short summary is
added to `seg_evaluation_report.json` and appears on the Model Performance
page. Healthy images are never used for training or for picking the
threshold.

## How severity is computed, and its limits

```
severity % = lesion pixels ÷ estimated leaf pixels × 100
```

- **Lesion pixels** come from the segmentation model (threshold `SEG_THRESHOLD`).
- **Leaf pixels** come from a simple colour rule, not a model: an Otsu
  threshold on HSV saturation. Leaves, including brown and yellow diseased
  parts, are more colourful than grey, white or dark backgrounds. Lesion
  pixels always count as leaf.
- If the leaf estimate covers less than `SEG_MIN_LEAF_FRACTION` (5 %) of the
  photo, no percentage is shown; only the red mask is.

Limits, which the UI also states:
- It is an **estimate**. On busy backgrounds (soil, other leaves, hands) the
  leaf outline can be wrong, which changes the percentage.
- The segmentation model only knows "diseased vs. not". It does not check
  which disease it is; the classifier does that.
- It only runs when the classifier is **highly confident** and the disease
  is **not** a "healthy" class. Otherwise the status is `skipped_unreliable`
  or `skipped_healthy`.
- The model inherits the biases of its training set. A model trained on one
  crop or one camera will do worse on others. Report the dataset name next
  to any number.
- The mild/moderate/severe cut-offs are not agronomic standards. Agree them
  with an expert before advising farmers on them.

## Where it shows up

- API: new optional fields on the predict response (`segmentation_status`,
  `lesion_mask_base64`, `severity_percent`, `severity_band`,
  `segmentation_note`), plus `GET /api/segmentation-report` and
  `GET /api/segmentation-training-metrics`. See `docs/api.md`.
- Account Mode result card: an "Affected area" button next to
  Original / Grad-CAM, with the severity line and note.
- Farmer Mode: one line, "About 18% of the leaf looks affected (moderate)",
  and a "Show affected area" button. It is **not spoken**, because Farmer
  Mode audio uses pre-recorded clips and cannot say arbitrary numbers.
- Admin monitoring page: a "Lesion segmentation (test set)" card (it says
  "Not trained yet" only on a machine without `models/lesion_seg_model.pt`).
