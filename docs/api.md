# API Documentation

Two HTTP layers exist:

- **Node/Express backend** (default `http://localhost:5000`) -- the public
  API the frontend talks to. Proxies to the ML service, adds upload
  validation and rate limiting.
- **Python FastAPI ML service** (default `http://localhost:8000`) -- owns
  all ML/RAG/LLM logic. Interactive docs available at
  `http://localhost:8000/docs` (FastAPI's built-in Swagger UI) when running.

All endpoints below are described at the **backend** path (`/api/...`).

> **v2 service boundary.** The ML service is internal-only: every `/api/*`
> request to it must carry `X-Internal-Token: <ML_INTERNAL_TOKEN>`, which only
> the backend sends. Browsers and other clients get `401`. `GET /healthz` (no
> data) is the only unauthenticated ML route, for container liveness probes.

## v2 access tiers

| Tier | Prefix | Auth | Limits |
|---|---|---|---|
| Guest / Farmer Mode | `/api/farmer/*` | none | `FARMER_PREDICT_RATE_LIMIT_PER_MIN` (6) photos/min/IP, `FARMER_RATE_LIMIT_PER_MIN` (60) req/min/IP, `FARMER_MAX_IMAGE_SIZE_MB` (4 MB); photo never stored; no personal data |
| Auth | `/api/auth/*` | – / cookie / Bearer | `AUTH_RATE_LIMIT_MAX` (20) per 15 min per IP |
| Account Mode | `/api/predict`, `/api/v2/*` | `Authorization: Bearer <access token>` | `PREDICT_RATE_LIMIT_PER_MIN` (20) |

## Authentication (JWT)

Access tokens are HS256 JWTs (`ACCESS_TOKEN_TTL_SECONDS`, default 15 min),
sent as `Authorization: Bearer ...`. Refresh tokens are random 48-byte values
stored **hashed** in `refresh_tokens`, delivered only as an `httpOnly`,
`Secure`, `SameSite=Strict` cookie (`agrisight_rt`, path `/api/auth`), and
rotated on every use. Presenting an already-rotated refresh token is treated
as theft: the whole token family is revoked.

| Route | Body | Success | Notes |
|---|---|---|---|
| `POST /api/auth/register` | `{email, password (10–72 chars), preferred_language?}` | `202 {status:"accepted", detail}` | Identical response whether or not the email exists; role is always `user`. |
| `POST /api/auth/login` | `{email, password}` | `200 {access_token, token_type, expires_in, user}` + refresh cookie | Any failure → `401 {"error":"invalid_credentials"}`. After `AUTH_MAX_FAILED_LOGINS` failures the account is locked for `AUTH_LOCKOUT_MINUTES` (same generic 401). |
| `POST /api/auth/refresh` | – (cookie) | `200` same shape as login + new cookie | `401 invalid_refresh` for unknown/expired/reused tokens. |
| `POST /api/auth/logout` | – (cookie) | `204` | Revokes the token family and clears the cookie. |
| `GET /api/auth/me` | – | `200 {user}` | `401 token_expired` tells the client to refresh. |
| `PATCH /api/auth/me` | `{preferred_language?, store_location_opt_in?}` | `200 {user}` | Opting out of location storage also erases stored plot coordinates. |
| `DELETE /api/auth/me` | – | `204` | Real deletion: user, tokens, plots, scans, follow-ups and stored images. |

Roles: `user` (default), `expert`, `admin`. Demo accounts for each role:
`cd backend && npm run seed` (dev only).

## POST /api/farmer/predict (guest)

Same request and response as `POST /api/predict` below, but no login.
Optional form field `language` (`en`, `hi`, ...). The image is forwarded to
the ML service and never written to disk; an anonymous scan row (no image,
no IP, no location, `user_id = NULL`, `mode = "farmer"`) is recorded for
monitoring only. The file's magic bytes must match its declared type.

## Farmer-Mode audio (guest)

| Route | Notes |
|---|---|
| `GET /api/farmer/audio/:key` | Pre-generated clip. `key` = `<lang>.<slug>.<field>`, e.g. `hi.prompt.cannot_tell`, `hi.tomato_late_blight.name`. `Cache-Control: public, max-age=604800`. `404 clip_missing` is logged; the app then uses the browser's speech synthesis as a flagged fallback. |
| `GET /api/farmer/audio-scripts/:lang` | Script text for the language: `{prompts, classes:{slug:{class_key, clips:{name, what_it_is, safe_steps}, sources, source_is_placeholder, placeholder_suppressed, reviewed_by_native_speaker}}, unreviewed:[files], available_clips:[keys]}`. When `ENV=production`, text derived only from placeholder documents is removed. |
| `POST /api/farmer/audio-fallback` | `{key}` -- the client reports that it had to use speech synthesis (logged, nothing stored). |

## Symptom questions (Step 5)

Offered when the prediction's `question_pair` is not null (top-2 calibrated
probabilities closer than `REFINE_MARGIN` and a *cited* question set exists).

| Route | Body / params | Response |
|---|---|---|
| `GET /api/farmer/questions?a=<class_key>&b=<class_key>&lang=hi` | – | `{pair, classes, audio_slug, questions:[{id, text, text_en, citations}], source_is_placeholder, likelihood_basis}` or `404` |
| `POST /api/farmer/refine` | `{candidates:[{class_key, probability}] (from top_candidates), answers:{q1:"yes"\|"no"\|"unsure"}}` | `{class_key, crop, diagnosis, confidence, confidence_level, candidates, still_close, note}` — same confidence tiers as the CNN |

## Streaming progress (Server-Sent Events, Step 7)

`POST /api/predict/stream` (Bearer) and `POST /api/farmer/predict/stream`
(guest) take the same multipart body and answer `text/event-stream`:

```
event: stage
data: {"stage":"validate","status":"start"}
event: stage
data: {"stage":"classify","status":"done","confidence_level":"high"}
...
event: result
data: { ...PredictionResponse (+ scan_id, plot_id, followup for accounts) }
```

Stages, in order: `validate`, `classify`, `explain`, `retrieve`, `generate`,
`verify`, `translate`; `status` is `start`, `done` or `skipped` (e.g. RAG is
skipped for unreliable results). Pipeline errors arrive as
`event: error` with `{status_code, detail, stage}`. Validation/auth/size/rate
errors before streaming starts are normal JSON responses. Events are emitted
by the ML pipeline as the work happens — there is no simulated timing.

## Monitoring (admin)

`GET /api/v2/admin/metrics?days=30` → `{total_scans, scans_per_day:[{date, farmer, account}], confidence_levels, share_low_or_unreliable, unreliable_reasons, ood_rejections, retrieval_status, per_class:[{class_key, n, mean_confidence, share_low_or_unreliable, histogram[10], weekly[]}], expert_labels:{n_reviewed, accuracy, per_class, note}}`. No personal data.

## Account Mode (`/api/v2`, Bearer token, Step 6)

All routes answer `404` (never `403`) for another user's plot/scan, so ids
cannot be probed.

| Route | Notes |
|---|---|
| `GET /api/v2/plots` · `POST /api/v2/plots` · `PATCH /api/v2/plots/:id` · `DELETE /api/v2/plots/:id` | `{name, crop?, sowing_date? (YYYY-MM-DD), location_label?, lat?, lng?}`; `lat/lng` are silently dropped unless the user opted in (`PATCH /api/auth/me {store_location_opt_in:true}`). Deleting a plot deletes its scans and images. |
| `GET /api/v2/plots/:id/timeline` | scans newest-first with `actions`, `followup` (`improved`/`same`/`worse`/`inconclusive`, indicative), `expert_label` |
| `GET /api/v2/scans/:id` · `GET /api/v2/scans/:id/image[?kind=gradcam]` · `DELETE /api/v2/scans/:id` | real deletion of the row and stored files |
| `POST /api/v2/scans/:id/dispute` | puts the scan in the expert queue |
| `POST /api/v2/scans/:id/actions` | `{action_type: sprayed\|removed_leaves\|did_nothing\|other, note?, remind_in_days? (default 7)}` |
| `GET /api/v2/reminders` | actions whose re-scan date has passed and that have no follow-up scan yet (in-app reminders) |
| `POST /api/predict` with `plot_id`, `followup_of` | stores the scan (image + Grad-CAM, EXIF-free) and, for `followup_of`, returns `followup: {outcome, basis}` |
| `GET /api/v2/risk?plot_id=[&lat=&lng=][&days=3..7]` | weather **risk indicator**: `{label:"risk indicator", disclaimer, weather_available, rules_available, results:[{rule_id, class_key, conditions, citation, source_is_placeholder, interpretation_notes, days:[{date, hours, matching_hours, level}]}]}`; `422 location_required` if the plot has no stored coordinates and none are passed (passed ones are not stored) |
| `POST /api/v2/refine` | same as `/api/farmer/refine` |
| `GET /api/v2/expert/queue` (expert/admin) | low / unreliable / disputed account scans without a review; farmer identity removed |
| `GET /api/v2/expert/scans/:id/image[?kind=gradcam]` (expert/admin) | |
| `POST /api/v2/expert/scans/:id/review` (expert/admin) | `{decision: confirm\|correct, corrected_class_key?, note?}` → `expert_reviews` + `reviewed_labels` (evaluation only; no automatic retraining) |

## Nearby help (guest, Step 4)

Coordinates are used for the single request: never stored, never written to
logs (access logs omit query strings and client IPs on `/api/farmer/*`),
rounded to ~110 m before being sent to the configured provider only.

| Route | Response |
|---|---|
| `GET /api/farmer/shops?lat=&lng=` | `{provider, attribution, shops:[{id,name,kind,lat,lng,phone,address,distance_m,map_url,source}], offices:[nearest curated centres], stock_disclaimer, office_fallback, provider_error, cached}` |
| `GET /api/farmer/help-centers/index` | `{states:[{state_slug, state, districts[]}]}` from `data/help_centers/*.json` |
| `GET /api/farmer/help-centers?state=&district=` or `?lat=&lng=` | `{centers:[...]}` curated offices / KVKs (each with `source_url`, `verified_on`) |
| `GET /api/farmer/geocode?q=` | `{places:[{name,lat,lng}], attribution}` (Nominatim, India only) |

A provider outage returns `200` with `shops: []`, `provider_error: true`,
`office_fallback: true`.

## POST /api/predict

Diagnose a plant disease from a leaf image.

**v2: requires `Authorization: Bearer <access token>`** (Account Mode). The
request/response contract is otherwise unchanged; v2 only *adds* fields
(`scan_id`, `plot_id`, and the fields documented in later sections).
Unauthenticated callers get `401` and should use `POST /api/farmer/predict`.
The scan is saved to the user's plot (`plot_id` form field, or the default
plot "My field"), and the image is stored with all EXIF/GPS metadata removed.

**Request**: `multipart/form-data` with field `file` (JPEG, PNG, or
WebP, max size per `MAX_IMAGE_SIZE_MB`, default 8MB), optional `language`,
optional `plot_id`.

**Response** (`200 OK`):

```json
{
  "diagnosis": "Late Blight",
  "crop": "Tomato",
  "confidence": 0.91,
  "confidence_level": "high",
  "is_reliable": true,
  "confidence_message": "High-confidence prediction.",
  "alternatives": [
    { "crop": "Tomato", "disease": "Early Blight", "confidence": 0.06 }
  ],
  "gradcam_image_base64": "<base64 PNG>",
  "gradcam_note": "Highlighted regions indicate areas that influenced the model's prediction.",
  "explanation": "## What is happening?\n...",
  "sources": [
    {
      "title": "Tomato Late Blight Guide",
      "organization": "Sample Extension",
      "page": 1,
      "source_url": null,
      "relevance_score": 0.83,
      "excerpt": "Late blight spreads rapidly in cool, wet weather..."
    }
  ],
  "retrieval_status": "success",
  "model_version": "1.0.0",
  "dataset_disclaimer": "This model is trained and evaluated primarily on the PlantVillage dataset..."
}
```

### v2 additive response fields

| Field | Meaning |
|---|---|
| `class_key` | Raw class id (e.g. `Tomato___Late_blight`) -- used for audio scripts, questions, risk rules |
| `unreliable_reason` | `null`, `low_confidence`, `not_a_leaf`, `unsupported_crop` (Step 5) |
| `top_candidates` | Top-5 `{class_key, crop, disease, probability}` (calibrated) |
| `calibrated` | `true` when temperature scaling from `model_config.json` was applied |
| `language` | Language actually used (`en` if the requested one is not in `SUPPORTED_LANGUAGES`) |
| `explanation` | **Always English** -- the evidence-grounded source of truth |
| `explanation_translated` | Machine translation of `explanation` into `language`, or `null` |
| `translation_backend` | `indictrans2` / `bhashini` / `none` |
| `translation_status` | `not_requested`, `translated`, `unavailable` (backend not installed / no keys), `failed` |
| `faithfulness` | `{checked, backend, total_sentences, unsupported_sentences, unsupported_rate, action}` (Step 5) |
| `question_pair` | Id of a cited symptom-question set when the top two are close, else `null` |
| `scan_id`, `plot_id` | Added by the backend for Account Mode |
| `segmentation_status` | Lesion-segmentation add-on: `success`, `model_not_available` (not trained), `disabled`, `skipped_healthy`, `skipped_unreliable` (not high confidence), `error`, `not_run` |
| `lesion_mask_base64` | PNG of the leaf with predicted lesions in red, only when `segmentation_status` is `success` |
| `severity_percent` | Estimated % of the leaf that is lesion (0–100, one decimal), or `null` if the leaf outline was too unclear |
| `severity_band` | `mild` / `moderate` / `severe` (cut-offs `SEG_SEVERITY_MILD_MAX`, `SEG_SEVERITY_MODERATE_MAX`), or `null` |
| `segmentation_note` | Plain-language caveat that severity is an estimate |

`sources` are the same citations for both the English and the translated
text -- translation never adds or removes evidence.

`retrieval_status` is one of: `success`, `insufficient_evidence`,
`knowledge_base_empty`, `skipped_low_confidence` (set when
`confidence_level` is `unreliable` and RAG/LLM are skipped entirely).

**Error responses:**

| Status | Meaning |
|---|---|
| `400` | No file provided |
| `401` | Missing/expired access token (v2) |
| `422` | Invalid/unusable image (wrong type, too small, too blurry, corrupt) |
| `422` | Unsupported file type (caught by backend before reaching the ML service) |
| `503` | Model not trained/loaded yet |
| `503` | ML service unreachable from the backend |
| `500` | Unexpected internal error (never includes a raw stack trace) |

## GET /api/health

Aggregated health check.

```json
{
  "backend": "ok",
  "ml_service": {
    "status": "ok",
    "model_loaded": true,
    "knowledge_base_ready": true,
    "llm_reachable": true
  }
}
```

## GET /api/model-status

```json
{
  "model_loaded": true,
  "error": null,
  "backbone": "mobilenet_v2",
  "num_classes": 15,
  "model_version": "1.0.0",
  "seg_model_loaded": false,
  "seg_model_error": "Segmentation model not found: [...] It is optional ...",
  "seg_model_version": null
}
```

The `seg_*` fields describe the optional lesion-segmentation model (see
`docs/segmentation.md`).

## GET /api/knowledge-base-status

```json
{ "ready": true, "num_chunks": 214 }
```

## GET /api/analytics/history?limit=500

Returns logged predictions (no personal data -- see `docs/evaluation.md` /
Section 22 of the brief) for the analytics dashboard.

```json
{
  "predictions": [
    {
      "timestamp": "2026-08-26T10:15:00",
      "crop": "Tomato",
      "predicted_disease": "Late Blight",
      "confidence": 0.91,
      "confidence_level": "high",
      "top_alternatives": [{ "disease": "Early Blight", "confidence": 0.06 }],
      "model_version": "1.0.0",
      "retrieval_status": "success"
    }
  ],
  "count": 1
}
```

## GET /api/analytics/export.csv

Same data as above, flattened to CSV for direct Power BI ingestion (see
`docs/evaluation.md`).

## GET /api/evaluation-report

Returns the saved `models/evaluation_report.json` (accuracy, precision,
recall, F1, confusion matrix, per-class metrics). `404` if the model hasn't
been trained yet.

## GET /api/training-metrics

Returns the saved `models/training_metrics.json` (per-epoch history for both
training phases). `404` if the model hasn't been trained yet.

## GET /api/segmentation-report

Returns the saved `models/seg_evaluation_report.json` for the optional
lesion-segmentation model: test-set Dice and IoU (mean per image and micro
over all pixels), pixel precision/recall, boundary F1, the Dice distribution,
Dice by lesion size, and the worst images. `404` until the segmentation
model is trained (`python -m app.segmentation.train`).

## GET /api/segmentation-training-metrics

Returns `models/seg_training_metrics.json` (per-epoch train/val loss, val
Dice, val IoU for both phases). `404` until trained.

## Research-upgrade endpoints (October 2026)

All of these are additive; no existing field or route changed meaning.
Outbound failures always carry a `reason`: `timeout`, `dns`, `network`,
`proxy`, `http_<status>` (e.g. `http_429`) or `bad_response`.

### Farmer Mode (guest, no login)

| Method + path | What it does |
|---|---|
| `GET /api/farmer/weather?lat=&lng=` or `?place=Barabanki&days=7` | 1–7 day forecast. Providers tried in order (`WEATHER_PROVIDERS`, default Open-Meteo → MET Norway). If all fail, the last good copy up to `WEATHER_STALE_MAX_SECONDS` old is returned with `stale: true`. |
| `POST /api/farmer/followup` | `{question, candidates:[{class_key, probability}]}` → a trust-first answer to a follow-up question (same evidence and diagnosis gates as the main answer). Rate-limited like predict. |
| `POST /api/farmer/feedback` | `{kind: helped|not_helped|wrong_disease, class_key?, trust_level?}` → `204`. Anonymous: no scan id, image or location is stored. |
| `GET /api/farmer/shops`, `GET /api/farmer/help-centers` | Unchanged inputs. Responses now **always** include `kisan_call_centre {phone, hours, source_url}` and `kvk_finder_url`, so the farmer never gets an empty screen. Shop search widens through `SHOP_SEARCH_RADII_M` and errors carry `reason`. |

Weather response:

```json
{ "available": true, "place": {"lat": 26.93, "lng": 81.19},
  "source": "open-meteo", "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)",
  "fetched_at": "2026-10-30T09:12:00Z", "stale": false, "reason": null,
  "timezone": "Asia/Kolkata",
  "days": [{"date": "2026-10-30", "temp_min_c": 18.1, "temp_max_c": 30.4, "humidity_mean_pct": 61, "rain_mm": 0, "hours": 24}],
  "note": "Weather forecast only. ..." }
```

### Account Mode (`/api/v2`, Bearer token)

| Method + path | What it does |
|---|---|
| `GET /api/v2/risk?...` | Unchanged inputs; adds `forecast_days`, `fetched_at`, `stale`, `reason`. |
| `POST /api/v2/scans/:id/feedback` | `{kind}`; owner only (others get 404). `wrong_disease` marks the scan **disputed**, so it reaches the expert review queue. |
| `POST /api/v2/followup` | Same as the farmer follow-up, for logged-in users. |
| `GET /api/v2/admin/providers` (admin) — alias `GET /api/health/providers` | Live check of weather, Overpass, Nominatim and ML: `ok`, `latency_ms`, `reason`, plus a warning while `PROVIDER_USER_AGENT` is still the placeholder. |
| `GET /api/v2/admin/metrics` | Adds `answer_feedback` counts by kind. |

### Research (`/api/research`, roles `admin`, `expert`, `researcher`)

| Method + path | What it does |
|---|---|
| `GET /model-performance` | List of saved evaluation reports (`plantvillage-test`, and e.g. `plantdoc-test`, `field-test` once run). |
| `GET /model-performance/:reportId` | Accuracy, macro/weighted P/R/F1, per-class precision/recall/F1/support, confusion matrix, top confused pairs (with whether a symptom-question set exists), all derived from the confusion matrix. |
| `GET /model-performance/:reportId/samples?true=&pred=` | Example image ids for one confusion-matrix cell (only when the report was saved with `--save-predictions`). |
| `GET /reliability` | `models/reports/reliability.json` from `fit_all`: calibration, conformal coverage, Look-Check threshold, risk-coverage / AURC. `404` until fitted. |
| `POST /field-photos` (multipart) | `file` + `class_key`, `district`, `source`, `verified_by`, `notes?` → saved under `FIELD_TEST_DIR/<class_key>/` with location metadata stripped and a row in `manifest.csv`. Exact duplicates → `409`. |
| `GET /field-photos/summary` | `{total, by_class, evaluate_with}`. |

### ML service additions (internal; called by the backend with `ML_INTERNAL_TOKEN`)

`POST /api/followup`, `GET /api/research/reports`, `GET /api/research/reports/{id}`,
`GET /api/research/reports/{id}/samples`, `GET /api/research/reliability`.

New optional fields on every predict response:

| Field | Meaning |
|---|---|
| `trust` | `{level: verified | partly_verified | not_enough_evidence, mode: full | shared_only | none | healthy, evidence_strength: strong | weak | none, kept_claims, removed_claims[], nli_checked, sources_differ, why[], source_tiers, verified_sources, claims[]}` |
| `sources[].tier`, `tier_label` | 1 = Indian authority (ICAR, state agri university, govt), 2 = foreign extension service, 3 = unrated |
| `translation_fidelity` | `passed`, `failed_fidelity` (Hindi answer dropped, English kept) or `not_checked` |
| `conformal_set`, `conformal_coverage` | Set of classes that contains the true one ~95% of the time (only after `fit_all`) |
| `look_check` | `{on_leaf_ratio, on_lesion_ratio, fitted, on_leaf_threshold, on_lesion_threshold, downgraded, reason}` — share of Grad-CAM heat that falls on the leaf / lesion; only downgrades confidence once `fitted` |

## Error format

All errors follow the same shape:

```json
{ "error": "short_machine_readable_code", "detail": "Human-readable explanation." }
```

Raw stack traces are never returned to the client; full details are logged
server-side only (Node: `console.error`; Python: `logger.exception`).
