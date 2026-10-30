# Progress log — research upgrade (one continuous run, 2026-10-30)

Branch: `research-upgrade` (on top of the laptop's `9dae3c7`).
Statuses: IMPLEMENTED (code + tests) · TRAINED · VALIDATED · PRODUCTION-READY ·
BLOCKED (named reason). Nothing is PRODUCTION-READY.

## Status table

| Area | Feature | Status | Evidence / what is missing |
|---|---|---|---|
| Farmer fixes | Same-origin API, Vite proxy, nginx proxy | IMPLEMENTED | tests; real phone not tested |
| | HTTPS dev server, LAN CORS, cookie auto-secure | IMPLEMENTED | tests; real phone not tested |
| | Camera: manual hint, torch, gallery, reason messages, debug recorder | IMPLEMENTED | 16 tests in `farmerFixes.test.jsx`; threshold tuning BLOCKED (needs phone recordings) |
| | Resize before upload, retry / save-for-later screen | IMPLEMENTED | tests |
| | Weather card (Farmer) + forecast table (Account), Open-Meteo → MET Norway, stale copy | IMPLEMENTED | mocked-HTTP tests; live call not verified (no internet in build) |
| | Shops: name search, failover, radius steps | IMPLEMENTED | tests; live call not verified |
| | Kisan Call Centre + KVK link always shown | IMPLEMENTED | tests |
| | KVK / office directory | BLOCKED | needs verified entries from official pages (HUMAN_TODO 0.8); import tool IMPLEMENTED |
| | Provider health card, `/api/health/providers`, `smoke-providers`, `/check` page | IMPLEMENTED | tests |
| Metrics UI | Class-wise P/R/F1/support, confusion matrix, top confusions, compare, export | IMPLEMENTED + VALIDATED on PlantVillage test (n = 8,145) | numbers equal scikit-learn's report (test) |
| | Example images per matrix cell | IMPLEMENTED | needs `run_evaluation --save-predictions` on the laptop |
| Trust-first RAG | Policy, tiers, evidence matching, guard, structured claims, per-claim NLI, trust level, Hindi fidelity, follow-up, feedback | IMPLEMENTED | 15 + 4 tests; end-to-end with Ollama not run |
| | 66-case evaluation set + scorer + review sheet | IMPLEMENTED | run BLOCKED until Ollama + real KB documents (HUMAN_TODO 0.5–0.6) |
| | Knowledge base | PARTLY DONE | laptop has 36 real university-extension PDFs (US universities, all Tier 2) + 2 placeholders; **no Indian (Tier 1) documents**, and most diseases have only one publisher, so answers stay "partly verified" and chemicals are hidden |
| Reliability | Look-Check (leaf + lesion) | IMPLEMENTED | tests; threshold not fitted. Cannot catch green noise (negative result) |
| | Conformal prediction sets | IMPLEMENTED | tests; not fitted |
| | Risk-coverage / AURC, Reliability card | IMPLEMENTED | tests; not run on real data |
| | `fit_all` (one command) | IMPLEMENTED | must run on the laptop (dataset never left it) — HUMAN_TODO 0.3 |
| | Temperature scaling + OOD gate (pre-existing) | IMPLEMENTED, not TRAINED | same command |
| Segmentation | U-Net lesion model (pre-existing) | TRAINED + VALIDATED (88 images, mean Dice 0.782) | healthy-leaf false alarms and expert severity agreement not measured |
| Field data | Field-photo upload (research page), dedup, PlantDoc mapping | IMPLEMENTED | 0 field photos collected; PlantDoc not downloaded |
| Research | Active learning | IMPLEMENTED / experiment BLOCKED | needs expert-reviewed field scans |
| | AgriFusion-R multimodal fusion | IMPLEMENTED / training BLOCKED | needs ≥ 500 real multimodal cases |
| | Disease progression | IMPLEMENTED / BLOCKED | needs ≥ 50 plots × 4 scans |
| | Outbreak forecasting | IMPLEMENTED / BLOCKED | needs ≥ 300 historical observations |
| | Multi-label (mixed infection) | IMPLEMENTED / BLOCKED | needs ≥ 300 expert multi-label annotations |
| | Deep ensemble | IMPLEMENTED, not TRAINED | only needs CPU time |
| Human review | Hindi text, audio scripts | BLOCKED | export/import tool IMPLEMENTED (624 rows) — needs a native speaker |
| Testing | Real-phone test | BLOCKED | needs the user's phone (docs/PHONE_TESTING.md) |

## Commits in this run

1. Farmer Mode fixes: same-origin API + HTTPS dev, camera retry/resize, weather fallback, never-empty help, provider health
2. Model Performance dashboard + researcher role
3. Trust-first answers + trust panel + feedback
4. Follow-up questions, 66-case RAG evaluation set, tests
5. Look-Check, conformal sets, risk-coverage, `fit_all`, reliability section
6. Research tools: field test set upload, Hindi review export, reviewed-scan export, severity/trust columns
7. Documentation (this file and the others listed in README)

## Test counts (build environment, Linux container)

| Suite | Before (`a19c069`) | After |
|---|---|---|
| Backend (`node --test`) | 70 passed | 87 passed |
| Frontend (vitest) | 94 passed | 115 passed |
| ML service (pytest) | 146 passed, 1 skipped | 184 passed, 1 skipped |
| **Total** | **310** | **386** |

No test was deleted, skipped or weakened. One existing frontend test
(`symptomQuestions.test.jsx`) was flaky under load; its assertion was wrapped
in `waitFor` with the same expected value.

Also run: `oxlint` (clean), `vite build` (passes).

## What could not be done in the build environment, and why

- **No internet to the free providers** (Open-Meteo, MET Norway, Overpass,
  Nominatim): calls fail with `dns`, which the code classifies correctly.
- **No phone**, **no Ollama**, and **not the full dataset** (the PlantVillage
  images stayed on the laptop), so `fit_all`, the RAG evaluation and real
  phone tests must be run on the laptop.

## Provider check (fill in after `npm run smoke-providers` on the laptop)

| Provider | Result | Reason | Date |
|---|---|---|---|
| Open-Meteo | | | |
| MET Norway | | | |
| Overpass (1st) | | | |
| Overpass (2nd) | | | |
| Nominatim | | | |

## Real-phone testing (fill in, see docs/PHONE_TESTING.md Part D)

Phone / OS / browser: ____________

| # | Test | Result | Notes |
|---|---|---|---|
| 1 | Auto photo in daylight | | |
| 2 | Low light / torch | | |
| 3 | Network off before result | | |
| 4 | Gallery photo | | |
| 5 | Non-leaf photo | | |
| 6 | Weather card | | |
| 7 | Help near me (location on) | | |
| 8 | Help near me (village typed) | | |
| 9 | Hindi | | |
| 10 | Feedback buttons | | |
