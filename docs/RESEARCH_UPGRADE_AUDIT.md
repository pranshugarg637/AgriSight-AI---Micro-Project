# Research upgrade audit (October 2026)

Audit of the project at commit `9dae3c7` (laptop) / `a19c069` (build copy)
before the upgrade: what was broken or missing, the root cause found **in the
code**, and what was changed. "Verified" means checked by an automated test or
a real run in the build environment; anything that needs the internet, a
phone, Ollama or the dataset is marked as not verified.

## A. Farmer section ("image capture not working well", weather, shops)

| # | Symptom | Root cause in the code | Fix | Verified |
|---|---|---|---|---|
| A1 | Nothing works when the app is opened on a phone | `frontend/src/api/http.js` defaulted to `http://localhost:5000`; root `.env.example` also set `VITE_BACKEND_URL=http://localhost:5000`. On a phone, localhost is the phone | Same-origin `/api` by default; Vite dev proxy (`vite.config.js`) and nginx `/api/` proxy forward to the backend | Unit test for the URL; proxy config built. Real phone: **not verified** |
| A2 | Camera/location silently unavailable on the phone | Browsers allow `getUserMedia`/geolocation only on HTTPS or localhost; dev server was plain http | `DEV_HTTPS=1` → self-signed HTTPS (`@vitejs/plugin-basic-ssl`); camera errors now say *why* (insecure / denied / unsupported) | Unit tests for the reason logic. Phone: **not verified** |
| A3 | Login and API refused from the phone's address | CORS allowed only `localhost` origins; refresh cookie was always `Secure` | `CORS_ALLOW_LAN` (dev only, private IP ranges); `COOKIE_SECURE=auto` (Secure when the request is HTTPS) | Backend tests |
| A4 | Auto-capture never fires on some phones / nothing happens | Sharpness/brightness thresholds were set without a phone; no manual fallback hint | After 8 s the shutter pulses with "Press the big button…"; gallery button beside the shutter; torch; `?debug=1` metric recorder for real tuning | Frontend tests. Threshold tuning: **BLOCKED** (needs a phone) |
| A5 | Upload fails on mobile data, result lost | Full-resolution photos (5–12 MB) uploaded; on error a dead end | Resize to 1600 px / JPEG 0.85 before upload; failure screen with Try again / Save and check later / Take a new photo | Frontend tests |
| A6 | "Weather not working" | Weather existed only in Account Mode risk panel; one provider (Open-Meteo), no fallback; risk rules came from placeholder PDFs and are refused in production, so the panel often showed nothing | Farmer **Weather for my place** card; provider chain Open-Meteo → MET Norway (free, no key); last good copy shown marked "old"; reason codes; forecast table in the risk panel even without rules | Provider unit tests with mocked HTTP. Live call: **not verified** (no internet in build) |
| A7 | "Nearby shops not working" | Overpass query used only `shop=agrarian`/`garden_centre`, which few Indian shops have; one Overpass server; 15 s timeout; placeholder User-Agent (`you@example.com`) that OSM throttles | Name search (English + Hindi agri words), two Overpass servers with failover, radius steps 5→15→30 km, 30 s timeout, UA warning in provider health | Unit tests. Live: **not verified** |
| A8 | Help screen empty | `data/help_centers/` intentionally had no entries | Kisan Call Centre 1800-180-1551 and KVK finder link always shown; CSV import tool for verified KVK lists | Tests. KVK entries: **BLOCKED** (human must copy official data) |
| A9 | No way to see which external service is down | No health check for providers | `/api/health/providers`, admin Provider health card, `npm run smoke-providers`, `/check` page for phones | Tests; smoke test classifies the build's DNS failure correctly |

## B. Class-wise precision, recall, F1, confusion matrix

| # | Finding | Fix |
|---|---|---|
| B1 | Computed by `app/training/evaluate.py` and saved in `models/evaluation_report.json`, but **no UI** showed them; only raw JSON at `/api/evaluation-report` | Research → Model performance dashboard (§10 of evaluation.md) |
| B2 | No macro / balanced metrics, no "most confused pairs" | Derived exactly from the confusion matrix; test proves equality with scikit-learn's saved report |
| B3 | Only one (lab) test set | Multiple named reports (PlantDoc, own field set) and compare view |

## C. "Confident but incorrect" AI answers

| # | Root cause | Fix |
|---|---|---|
| C1 | The LLM was given the top-1 disease even when confidence was low, so it wrote confident advice for a possibly wrong disease | Diagnosis-controlled policy: full / shared_only / none / healthy |
| C2 | Any retrieved chunk could support advice, including placeholder or off-topic documents | Crop/disease matching and source tiers; disease-specific advice needs strong evidence |
| C3 | Free-text answer; the faithfulness check compared each sentence with *all* chunks | Structured claims citing evidence ids; NLI against the cited chunks only |
| C4 | Doses / chemicals could be invented | Number and chemical guard |
| C5 | No signal to the farmer about how much to trust the text | Trust level + panel, tier badges, feedback buttons that send "wrong disease" to the expert queue |
| C6 | Hindi translation could change numbers | Back-translation fidelity check |
| C7 | No way to measure any of this | 66-case evaluation set, baseline comparison, human review sheet |

## D. Over-confidence of the classifier (pre-existing, still open)

Green noise → "high" confidence. Calibration and OOD mechanisms existed but
were never fitted. Added Look-Check, conformal sets and a one-command
`fit_all`; **still not fitted on the real dataset** (HUMAN_TODO 0.3). Look-Check
does not catch green noise (documented negative result).

## E. Documentation inconsistencies found and fixed

| Where | Problem | Fix |
|---|---|---|
| `docs/model-card.md`, `docs/evaluation.md` §9, `docs/segmentation.md` §4, HUMAN_TODO | Said segmentation "not trained / no numbers", but `models/seg_evaluation_report.json` exists (mean Dice 0.782, 88 test images) | Real numbers copied with caveats |
| `.env.example` | `VITE_BACKEND_URL=http://localhost:5000` (breaks phones); `COOKIE_SECURE=true` | Empty / `auto`, with explanations |
| `README.md` | "Live weather API" listed as future work though Open-Meteo was integrated; outdated test count ("42+") | Updated |
