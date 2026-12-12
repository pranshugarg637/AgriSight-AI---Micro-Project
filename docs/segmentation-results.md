# Lesion segmentation: attention ResNet U-Net results

Every number on this page must be copied from a file that the code wrote:
`models/seg_ablation_results.md` / `.json` (ablation),
`models/seg_evaluation_report.json` (served model) and
`models/seg_healthy_report.json` (healthy leaves). Anything not yet run says
**PENDING – not yet run**. Do not fill this page with estimates or expected values.

How to produce the numbers: `docs/segmentation.md` §5.4.

## What is already known (from real runs)

| Item | Value | Source |
|---|---|---|
| Original MobileNetV2 U-Net, old 70/15/15 split, test mean Dice (n = 88) | 0.782 | `models/seg_evaluation_report.json`, 2026-09-27 |
| Duplicate audit of the Leaf Disease Kaggle set (588 images) | 0 exact duplicates, 5 near-duplicate pairs (00066/00116, 00080/00306, 00009/00136, 00011/00331, 00153/00279) | thumbnail check run on 2026-12-07; `models/seg_dataset_audit.json` is written on the next training run |
| Parameters | MobileNetV2 U-Net 2.56 M; attention ResNet-34 U-Net 28.1 M | counted from the model code |

The 0.782 result is **not comparable** with the table below: it used a
different split and no duplicate grouping. Variant A retrains the same
network on the new split.

## Ablation (split: 80/10/10, seed 42; training seeds 42, 43, 44)

| Variant | Description | Val Dice | Test mean Dice (mean ± std) | 95% CI | Small-lesion Dice | Worst image | CPU s/img |
|---|---|---|---|---|---|---|---|
| A | U-Net, MobileNetV2 (baseline) | PENDING – not yet run | PENDING – not yet run | PENDING | PENDING | PENDING | PENDING |
| B | U-Net, ResNet-34, plain bottleneck | PENDING – not yet run | PENDING – not yet run | PENDING | PENDING | PENDING | PENDING |
| C | B + attention gates | PENDING – not yet run | PENDING – not yet run | PENDING | PENDING | PENDING | PENDING |
| D | C + channel attention | PENDING – not yet run | PENDING – not yet run | PENDING | PENDING | PENDING | PENDING |
| E | D + ASPP = full attention ResNet U-Net | PENDING – not yet run | PENDING – not yet run | PENDING | PENDING | PENDING | PENDING |
| F | E without dropout / weight decay | PENDING – not yet run | PENDING – not yet run | PENDING | PENDING | PENDING | PENDING |
| G | E + L1 penalty | PENDING – not yet run | PENDING – not yet run | PENDING | PENDING | PENDING | PENDING |
| H | E + Focal-Tversky loss | PENDING – not yet run | PENDING – not yet run | PENDING | PENDING | PENDING | PENDING |
| I | E with ASPP rates (1, 2, 4) | PENDING – not yet run | PENDING – not yet run | PENDING | PENDING | PENDING | PENDING |

When the ablation has run, replace this table with the contents of
`models/seg_ablation_results.md` (it also has micro Dice, IoU, precision,
recall and boundary F1).

## Confirmatory comparison (decided before any test result was seen)

| Comparison | Mean Dice difference (E − A) | 95% CI | Wilcoxon p |
|---|---|---|---|
| E vs A | PENDING – not yet run | PENDING | PENDING |

All other comparisons in `seg_ablation_results.md` are exploratory.

## Healthy-leaf false alarms

| Model | Healthy images | Share with any predicted lesion | Mean predicted area |
|---|---|---|---|
| Served model | PENDING – not yet run | PENDING | PENDING |

## Still not validated after these runs

- Severity % against expert-annotated severity scores.
- Field photographs (all masks come from one Kaggle source with simple backgrounds).
- The 0.87 Dice target is a goal; report whatever the runs give.
