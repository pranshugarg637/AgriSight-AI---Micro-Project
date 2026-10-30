# HUMAN_TODO — things only a person can do

Everything below has a working *mechanism* in the code; what is missing is
real-world content, review, a real phone, or a run on the machine that has
the dataset. Nothing here was invented to fill the gap.

**Start with Part 0** (the research upgrade, October 2026). It is written as
easy steps for Windows. "Open a terminal" means: press the Windows key, type
`cmd`, press Enter. The project folder is `D:\MicroProject`.

## Part 0 — Research upgrade: do these in order

### 0.1 First run after the upgrade (10 minutes) — needed for everything else

1. Open a terminal and type:
   ```
   cd /d D:\MicroProject\backend
   npm install
   npm run migrate
   ```
   `migrate` adds the new feedback table and two scan columns. It does not
   delete anything.
2. Open `D:\MicroProject\.env` in Notepad. Change the line
   `PROVIDER_USER_AGENT=...you@example.com...` so it has **your** e-mail.
   Save. (Free map and weather services block the placeholder.)
3. Still in the backend folder, type:
   ```
   npm run smoke-providers
   ```
   Each line says `OK` or the reason it failed (`dns`, `timeout`, `http_429`…).
   Write the result in `docs/PROGRESS.md` → "Provider check". If something
   fails on college Wi-Fi, try a phone hotspot.

### 0.2 Test on a real phone (30 minutes) — not done yet

Follow `docs/PHONE_TESTING.md` step by step, and write the table in Part D
into `docs/PROGRESS.md`. This is the only way to know the camera fixes work.

### 0.3 Fit the reliability layers on your model (1–2 hours, mostly waiting) — BLOCKING for any real farmer use

Without this, a random green image still gets a "high confidence" disease.
1. Open a terminal:
   ```
   cd /d D:\MicroProject\ml-service
   venv\Scripts\activate
   python -m app.calibration.fit_all --max-samples 2000
   ```
2. Leave it running. When it finishes it prints a summary and writes
   `models\reports\reliability.json`. Your old settings are backed up as
   `models\model_config.pre_fit_all.json`.
3. Restart the ML service. Open the app → **Account → Research**: the
   "Reliability" card now shows the real numbers.
4. Copy the printed numbers into `docs/evaluation.md` §4 and §11 (replace
   `_not run_`). If a number is bad, write it anyway.
5. (Better) Take 100–300 photos of things that are **not** leaves (hands,
   soil, walls, sky, paper, other plants), put them in
   `D:\MicroProject\data\ood_junk\`, and run it again with them:
   `python -m app.calibration.fit_all --max-samples 2000 --junk-dir ..\data\ood_junk`

### 0.4 Example images in the confusion matrix (20 minutes)

```
cd /d D:\MicroProject\ml-service
venv\Scripts\activate
python -m app.training.run_evaluation --save-predictions
```
Now clicking a cell on the Research page shows example photos.

### 0.5 Real knowledge-base documents (a few hours) — needed for useful answers

The trust-first answers only say what a document says. Your knowledge base
already has 36 real US university-extension PDFs (Tier 2). What is missing:
**Indian (Tier 1) documents**, and a **second publisher** for diseases that
have only one (e.g. cedar apple rust has only University of Kentucky). Until
then answers stay "partly verified" and chemical treatments are hidden.
1. Download official PDFs (ICAR institutes, state agricultural universities,
   state agriculture departments, then more foreign extension services). See
   `docs/knowledge-base-guide.md`.
2. Put each PDF in `knowledge_base\documents\` with a `.meta.json` file next to
   it giving `organization`, `publisher`, `country`, `url`. The **source tier**
   (1 = Indian authority, 2 = foreign extension, 3 = other) is decided from
   these fields — check that each new document gets the tier you expect on
   the Sources list.
3. Delete the two placeholder PDFs, then run `python -m app.rag.ingest` and
   `python -m app.rag.coverage`.

### 0.6 Run the answer evaluation (1 hour + human review)

Needs Ollama running (`ollama serve`) and 0.5 done.
```
cd /d D:\MicroProject\ml-service
venv\Scripts\activate
python -m app.trust.evaluate --baseline
python -m app.trust.evaluate
```
Then open `data\rag_eval\review_sheet.csv` in Excel. For each row fill the
`human_*` columns (correct / safe / useful / understandable: yes or no). Best
done by an agronomist. Save as CSV, then run
`python -m app.trust.evaluate --score-review` and copy the table into
`docs/evaluation.md` §12.

### 0.7 Hindi review (a native speaker, 2–4 hours)

```
cd /d D:\MicroProject
python scripts\hindi_review.py export
```
Open `data\hindi_review.csv` in Excel. The reviewer only types in the
`corrected_hindi` column where the Hindi is wrong or unnatural (624 rows; most
are fine). Save as CSV (UTF-8), then:
```
python scripts\hindi_review.py import data\hindi_review.csv --reviewer "Reviewer Name"
python scripts\generate_audio.py --only-changed
```

### 0.8 Help centres for your district (1 hour)

The Kisan Call Centre (1800-180-1551) and the KVK finder link are now shown
on every help screen, so the farmer is never left with nothing. To also show
the nearest KVK / agriculture office:
1. Open `data\help_centers\kvk_template.csv` in Excel. **Delete the EXAMPLE
   row.**
2. Add one row per office, copied from the official page
   (https://kvk.icar.gov.in/ or the state agriculture department). Fill
   `source_url` with the exact page and `verified_on` with today's date
   (YYYY-MM-DD). Add `lat`/`lng` if the page gives them.
3. Save as CSV, then:
   ```
   cd /d D:\MicroProject\backend
   npm run import-help-centers -- ..\data\help_centers\kvk_template.csv --dry-run
   npm run import-help-centers -- ..\data\help_centers\kvk_template.csv
   ```
   The dry run lists rows that would be rejected and why.

### 0.9 Field test set — real accuracy on farm photos (ongoing)

1. Make your own account an admin once (`cd backend`, then
   `npm run set-role -- your@email.com admin`), log out and log in again →
   **Account → Research** → "Field test set".
2. Upload real farm photos **only when an expert has confirmed the disease**.
   Aim for 20+ per disease you want to report on.
3. Check that none are copies of PlantVillage images:
   `python -m app.research.dedup ..\data\field_test --against ..\data\plantvillage`
4. Run the command the card shows. A new report "field-test" appears on the
   Model performance page. Report that number next to the lab number.
Optional: do the same with the public PlantDoc test set (evaluation.md §13).

### 0.10 Research models that are BLOCKED by missing data

These are coded and tested but **must not be trained on invented data**. Each
script refuses to run and prints exactly what it needs:

| Task | Needs | Command once you have it |
|---|---|---|
| AgriFusion-R (photo + symptoms + weather + stage) | 500+ expert-verified cases in `data/multimodal/manifest.jsonl` | `python -m app.research.train_fusion` |
| Disease progression | 50+ plots with 4+ scans each — collect via Account Mode, then `npm run export-series` | `python -m app.research.temporal` |
| Outbreak forecasting | 300+ historical observations (date, district, crop, present yes/no) in `data/outbreak/observations.csv` | `python -m app.research.outbreak` |
| Mixed infections (multi-label) | 300+ expert multi-label annotations in `data/multilabel/annotations.jsonl` | `python -m app.research.multilabel` |
| Active learning experiment | Expert labels on queued scans (`npm run export-reviewed`) | see `docs/RESEARCH_METHODOLOGY.md` §5 |
| Deep ensemble | Only CPU time (several hours) | `python -m app.research.ensemble --members 3` |

### 0.11 Tune the automatic photo capture (optional)

See `docs/PHONE_TESTING.md` Part E (`?debug=1`, record, download). Send the
file to whoever maintains the code; thresholds are not changed automatically.

## Deployment (verify once)

- [ ] **Docker Compose was not built or run in the build environment** (no
  Docker daemon, no registry access). `docker compose config` validates.
  Run `docker compose up --build` once on your machine and fix anything that
  differs on Windows (e.g. line endings, file sharing for `./models`).
- [ ] Windows: after pulling v2, run `npm install` in `backend/` and
  `frontend/` again (new packages incl. the native `better-sqlite3`), and
  `pip install -r ml-service/requirements.txt` (minimum versions were raised
  for security fixes).

## Step 1 — Auth / deployment

- [ ] **Set real secrets** in `.env` for anything beyond local dev:
  `JWT_SECRET` (≥ 32 random chars) and `ML_INTERNAL_TOKEN` (≥ 24 chars), and
  `ENV=production`. Both services refuse to start in production without them.
- [ ] Decide whether demo accounts should exist anywhere shared; `npm run seed`
  refuses to run in production unless `--force` is passed.

## Step 2 — Languages

- [ ] **Native-speaker review of `frontend/src/i18n/locales/hi.json`.** All
  Hindi UI strings were machine-drafted during the build. After review, set
  `"_meta": {"reviewed_by_native_speaker": true}`.
- [ ] Choose the translation backend for explanations: install IndicTrans2
  (`pip install transformers sentencepiece IndicTransToolkit`, first request
  downloads the model) **or** obtain Bhashini keys (`BHASHINI_USER_ID`,
  `BHASHINI_API_KEY`). Neither was reachable from the build environment, so
  real translation quality is **unverified**.
- [ ] Run `python -m app.translation.drift_check --lang hi` once a backend
  works and have a native speaker look at the lowest-scoring sentences.
- [ ] To add a third language (e.g. Marathi `mr`): add
  `frontend/src/i18n/locales/mr.json` (copy `en.json`, translate, set
  `_meta.nativeName` to "मराठी"), add `audio_scripts/mr/` (copy `audio_scripts/en/`
  and translate the `clips` values), add `mr` to `SUPPORTED_LANGUAGES`, and run
  `python scripts/generate_audio.py --lang mr`.

## Step 3 — Farmer Mode audio

- [ ] **Native-speaker review of every file in `audio_scripts/hi/`** (and of
  the English wording in `audio_scripts/en/` for plain, farmer-friendly
  language). Set `"reviewed_by_native_speaker": true` per file after review.
- [ ] **Replace the robotic espeak-ng clips** in `audio_clips/` with human
  recordings (`python scripts/generate_audio.py --backend prerecorded --source-dir <folder>`)
  or a proper Indic TTS voice (`--backend coqui --coqui-model <model>`).
- [ ] **Safe-step scripts for 34 of 38 classes are intentionally empty**
  (`"what_it_is": null, "safe_steps": null`, see `todo_human` in each file).
  For each class, add text taken *only* from a real document you have added
  to `knowledge_base/documents/`, and list that document in the file's
  `sources`. The two tomato-blight scripts that do have steps come from the
  **placeholder** PDFs (`source_is_placeholder: true`) and are removed
  automatically when `ENV=production` — rewrite them from a real source.

## Step 4 — Help finder

- [ ] **Fill `data/help_centers/`** (currently no real entries, by design).
  Follow `data/help_centers/README.md`: one file per state, entries copied
  from official directories (ICAR/ATARI KVK list, state agriculture
  department district offices), each with `source_url` and `verified_on`.
  Add `lat`/`lng` where the directory provides them so "nearest office" works.
- [x] National helpline: the Kisan Call Centre (1800-180-1551, 6:00–22:00,
  source mkisan.gov.in) is now always shown (`KISAN_CALL_CENTRE_*` in `.env`).
  Re-check the number on the official page before a public pilot.
- [ ] Set `PROVIDER_USER_AGENT` to include a real contact e-mail (OSM usage
  policy) before any public deployment; for heavy use, run your own
  Overpass/Nominatim instance or switch to `SHOP_PROVIDER=google` with a key.
- [ ] Live Overpass/Nominatim/weather calls were **not** verified from the build
  environment (no network); run `npm run smoke-providers` (Part 0.1).

## Step 5 — Diagnosis quality

- [ ] **(Blocking for any pilot) Run calibration + OOD fitting on your machine** — a random
  green-noise image currently gets a *high-confidence* disease label (evaluation.md §4).
  The dataset never left your machine, so this could not be done during the build:
  `cd ml-service && python -m app.calibration.fit`. Then copy the printed
  numbers into `docs/evaluation.md` §4 and commit `docs/figures/reliability_test.png`.
- [ ] **Collect a real junk set** (≈100–300 photos: hands, soil, walls, sky,
  documents, other crops/weeds, *field* photos of unsupported plants) into
  `data/ood_junk/` and re-run with `--junk-dir ../data/ood_junk`.
- [ ] **Add real knowledge-base documents** (see `docs/knowledge-base-guide.md`),
  delete the two placeholder PDFs, re-ingest, and run `python -m app.rag.coverage`.
- [ ] **Symptom questions**: the only set
  (`knowledge_base/questions/tomato_early_blight__vs__tomato_late_blight.json`)
  is derived from the placeholder PDFs and refused in production. Re-write it
  from real documents and add sets for other confusable pairs (look at the
  confusion matrix in `models/evaluation_report.json` for the most-confused
  pairs), each question citing a document quote. Have an agronomist check the
  `p_yes` constants.
- [ ] **Faithfulness**: with Ollama and the NLI model available, collect ~50
  real responses (`FAITHFULNESS_ACTION=flag`) and run
  `python -m app.faithfulness.evaluate`; report the unsupported-claim rate.

## Step 6 — Account Mode

- [ ] **Risk rules**: the two rules in `knowledge_base/risk_rules/` come from the
  placeholder PDFs and are refused in production. Write rules from real
  documents (exact numbers from the quote, units converted and explained in
  `interpretation_notes`). Ask an agronomist whether "precipitation > 0 mm"
  is an acceptable leaf-wetness proxy for your region, or add a cited
  humidity/duration condition instead.
- [ ] **Spray-window advisor**: not built — needs a cited source for rain-free
  hours / wind-speed limits before any spraying.
- [ ] **Open-Meteo** was not reachable from the build environment; verify
  `GET /api/v2/risk?plot_id=<id>&lat=..&lng=..` on a connected machine and
  check Open-Meteo's terms for your usage (free tier is non-commercial).
- [ ] Schedule `cd backend && npm run retention` daily (Windows Task Scheduler / cron).
- [ ] Recruit at least one agronomist as `expert` (create the user, then
  `UPDATE users SET role='expert' WHERE email='...'`) so the review queue and
  expert-label accuracy in monitoring mean something.

## Step 7 — Monitoring / hardening

- [ ] Run the robustness suite on your machine and paste the table into
  `docs/evaluation.md` §7: `python -m app.evaluation.robustness --max-samples 1000`.
- [ ] Re-run `npm audit` / `pip-audit` before each release; `chromadb` had open
  advisories with no fixed release at build time (see `docs/privacy.md`).
- [ ] If you deploy publicly: self-host the Google Fonts (privacy), put the
  backend behind HTTPS, set `TRUST_PROXY` correctly, and set `CORS_ORIGINS`
  to your real frontend origin only.

## Step 8 — Offline

- [ ] Generate the browser model: `cd ml-service && pip install onnx onnxruntime && python -m app.export.onnx_export`
  (writes `frontend/public/models/`; run it again after calibration so the
  temperature/OOD thresholds are included).
- [ ] Measure the quantisation effect: `python -m app.export.onnx_export --compare-on-test 2000`;
  only switch the web default to int8 if accuracy/agreement stay close.
- [ ] Test the PWA on a real low-end Android phone: install, "Save for offline
  use", airplane mode, take a photo, reconnect, check the queued result.

## Lesion segmentation add-on (optional)

- [x] Segmentation model trained (Leaf Disease Kaggle, 2026-09-27; test mean
  Dice 0.782 on 88 images) and the numbers copied into `docs/segmentation.md`
  §4 and the model card.
- [ ] Measure false alarms on **healthy** leaves (the test set had no empty
  masks) and compare severity % with an expert's severity score on ~30 photos.
- [ ] Ask an agronomist whether the mild/moderate/severe cut-offs (10 % / 25 %)
  make sense for your crops, and change `SEG_SEVERITY_*` in `.env` if not.
- [ ] Native-speaker review of the new Hindi strings (`segmentation.*`,
  `farmer.affected`, `farmer.showAffected` in `hi.json`).
