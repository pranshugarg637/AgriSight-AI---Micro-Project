# AgriSight AI — Evidence-Grounded Plant Disease Decision Support System

> **v2** adds a no-login, camera-first, voice-first **Farmer Mode** (Hindi +
> English, spoken results, nearby help, shopkeeper card, offline quick check)
> and a JWT **Account Mode** (plots, history, follow-ups, weather risk
> indicator, expert review, monitoring). Start with
> [docs/v2-plan.md](docs/v2-plan.md), [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md)
> and — before any real use — [docs/HUMAN_TODO.md](docs/HUMAN_TODO.md).

> **Research upgrade (October 2026)** — phone-ready Farmer Mode (HTTPS dev
> server, same-origin API, camera fallbacks, free weather with fallback,
> better shop search, helpline always shown), a **Model performance**
> dashboard (class-wise precision / recall / F1 / support + confusion matrix),
> **trust-first answers** (the diagnosis decides what may be said; every claim
> cites and is checked against evidence), Look-Check, conformal prediction
> sets and research modules. What works, what was measured and what is
> BLOCKED: [docs/PROGRESS.md](docs/PROGRESS.md). Phone steps:
> [docs/PHONE_TESTING.md](docs/PHONE_TESTING.md). Your to-do list in easy
> steps: [docs/HUMAN_TODO.md](docs/HUMAN_TODO.md) Part 0.

A confidence-aware plant disease diagnosis system that pairs a specialized
computer-vision model with Grad-CAM explainability and retrieval-augmented,
evidence-grounded recommendations -- built as a college decision-support
project.

## This is not "ChatGPT for plants"

A general-purpose multimodal LLM can often guess a plant disease from a
photo. This project is deliberately **not** that. It's a controlled,
measurable, explainable, evidence-grounded agricultural decision-support
system, built by combining:

**Specialized Computer Vision** + **Confidence Estimation** + **Explainability**
(Grad-CAM) + **Curated Agricultural Knowledge** + **RAG** + **Grounded LLM
Generation** + **Measurable Evaluation**

See `docs/architecture.md` for the reasoning behind every one of these
design choices.

## How it works

```
Leaf photo
   → image quality validation
   → specialized CNN (MobileNetV2, transfer learning)
   → confidence-aware diagnosis (high / low / unreliable)
   → differential diagnosis (top alternatives)
   → Grad-CAM visual explanation
   → (optional) lesion segmentation → red "affected area" mask + severity estimate
   → structured query → RAG retrieval over curated agricultural PDFs
   → grounded LLM generation (Ollama / llama3.2), constrained to retrieved evidence only
   → farmer-friendly explanation + citations
```

If the CNN is unreliable, or retrieval finds no relevant evidence, the
system says so explicitly rather than guessing or inventing an answer.

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | React 19 + Vite |
| Backend | Node.js + Express |
| ML/RAG service | Python + FastAPI |
| Computer vision | PyTorch, MobileNetV2 / EfficientNet-B0 (transfer learning) |
| Explainability | Grad-CAM |
| Lesion segmentation (optional) | U-Net on MobileNetV2, evaluated with Dice / IoU (`docs/segmentation.md`) |
| Vector database | Chroma |
| Embeddings | Sentence Transformers (`all-MiniLM-L6-v2`) |
| LLM | Ollama, running `llama3.2` locally |
| Analytics | JSONL prediction log → CSV export → Power BI |

## Project structure

```
frontend/           React app
backend/             Node/Express API gateway (proxies to ml-service; no ML logic)
ml-service/         Python FastAPI service: CNN, Grad-CAM, RAG, LLM
  app/
    training/       Dataset loading, model factory, train/evaluate scripts
    inference/      Inference service, confidence logic, Grad-CAM, image validation
    rag/            PDF ingestion, chunking, vector store, retrieval
    services/       LLM client (Ollama), prediction logging
    api/            FastAPI routers
    schemas/        Pydantic response models
knowledge_base/
  documents/        Curated agricultural PDFs (+ optional .meta.json sidecars)
data/               Generated: dataset, vector DB, prediction logs (gitignored)
models/             Generated: trained model + metrics (gitignored)
tests/
  ml-service/       pytest suite
docs/               architecture.md, model.md, rag.md, api.md, evaluation.md, setup.md
scripts/            Utility scripts
.env.example        All configuration in one place
```

## v2 documentation map

| Doc | What it covers |
|---|---|
| `docs/setup.md` | Local setup, Docker Compose, tests |
| `docs/api.md` | Every endpoint (auth, farmer, account, expert, admin, SSE) |
| `docs/architecture.md` | Layers, Farmer Mode, help finder, account mode, offline |
| `docs/evaluation.md` | Metrics — and which ones are not measured yet |
| `docs/segmentation.md` | Optional lesion segmentation: Dice/IoU, masked datasets, severity estimate |
| `docs/rag.md`, `docs/knowledge-base-guide.md` | Retrieval, safety rule, adding real documents |
| `docs/privacy.md`, `docs/model-card.md` | Data handling, security, model limits |
| `docs/HUMAN_TODO.md` | Content, reviews and keys only a person can supply (Part 0 = easy steps) |
| `docs/PROGRESS.md` | Status of every feature (IMPLEMENTED / TRAINED / VALIDATED / BLOCKED), test counts |
| `docs/PHONE_TESTING.md` | Testing on a real phone from a Windows laptop |
| `docs/RESEARCH_METHODOLOGY.md` | Trust-first answers, Look-Check, conformal sets, research modules, threats to validity |
| `docs/RESEARCH_UPGRADE_AUDIT.md` | What was broken, root cause in the code, what changed |
| `docs/UI_PRESERVATION_REPORT.md` | How the existing UI was kept |

## Quick start

Full walkthrough (including Kaggle dataset download) is in
**[docs/setup.md](docs/setup.md)**. Short version:

```bash
# 1. Configure
cp .env.example .env

# 2. Download PlantVillage from Kaggle into data/plantvillage/ (see docs/setup.md)

# 3. ML service
cd ml-service
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python -m app.training.train              # trains the model
python -m app.rag.ingest                   # ingests knowledge_base/documents/*.pdf
ollama pull llama3.2 && ollama serve       # local LLM (separate terminal/service)
uvicorn app.main:app --reload --port 8000

# 4. Backend (new terminal)
cd backend
npm install
npm run seed        # optional demo accounts (dev only)
npm run dev

# 5. Frontend (new terminal)
cd frontend
npm install
npm run dev
```

Then open the frontend URL Vite prints (typically http://localhost:5173).
To use it on a phone, see [docs/PHONE_TESTING.md](docs/PHONE_TESTING.md).

## Configuration

Every threshold and path is an environment variable -- see `.env.example`.
Notably:

- `HIGH_CONFIDENCE_THRESHOLD` / `LOW_CONFIDENCE_THRESHOLD` -- confidence
  tiering boundaries (defaults 0.80 / 0.60)
- `RAG_TOP_K` / `RAG_MIN_RELEVANCE_SCORE` -- retrieval breadth and relevance
  cutoff
- `LLM_MODEL` / `OLLAMA_BASE_URL` -- which local model to call and where

## Testing

```bash
# ML service (184 tests + 1 skipped: model, Grad-CAM, confidence, RAG,
# trust-first answers, conformal, Look-Check, research modules, API contract)
cd tests/ml-service && pytest -v

# Backend (87 tests: auth, farmer/account/research routes, providers, trust feedback)
cd backend && npm test

# Frontend (115 tests: upload flow, farmer fixes, model performance, ...)
cd frontend && npm test
```

## API documentation

See [docs/api.md](docs/api.md) for the full endpoint reference, or run the
ML service and visit `http://localhost:8000/docs` for interactive Swagger
docs.

## Evaluation

See [docs/evaluation.md](docs/evaluation.md) for the CV metrics
(accuracy/precision/recall/F1/confusion matrix), the manual RAG evaluation
methodology, and the Power BI data export.

## Limitations

- **PlantVillage is lab-style data.** The model is trained and evaluated
  primarily on PlantVillage, which uses controlled backgrounds and
  lighting. Real-world field photos (cluttered backgrounds, variable
  lighting, phone-camera artifacts) will likely see lower accuracy. This is
  surfaced to the user in every response, not just in this document.
- **Reliability layers are not fitted yet.** Until `python -m app.calibration.fit_all`
  is run on the dataset machine, a random green image can still get a
  "high confidence" label (docs/evaluation.md §4, §11).
- **The knowledge base ships with two illustrative placeholder PDFs**, not a
  production-ready agricultural knowledge base. Replace
  `knowledge_base/documents/` with real ICAR/FAO/university extension
  documents before treating this as more than a demo (see
  `docs/setup.md` and `docs/rag.md`).
- **Grad-CAM shows correlation, not proof of correctness.** It highlights
  which pixels influenced the prediction; it does not verify the model's
  reasoning is medically/agriculturally sound.
- **Ollama must be running locally** for the LLM generation step; if it's
  unreachable, the API still returns the diagnosis, confidence, Grad-CAM,
  and sources -- only the natural-language `explanation` field is omitted.

## Future work (explicitly out of scope for this MVP)

- Multi-agent orchestration frameworks (e.g. LangGraph)
- Real-time streaming infrastructure
- A production RAG-evaluation platform (RAGAS or similar)
- Native mobile application (the web app works on phones; see docs/PHONE_TESTING.md)
- Additional crop/disease coverage beyond PlantVillage's classes
- Collecting the field test set (the upload and evaluation path exists:
  docs/evaluation.md §13)

## Team structure

| Role | Responsibilities |
|---|---|
| Knowledge Engineer + QA + Documentation | Curating `knowledge_base/documents/`, metadata sidecars, RAG evaluation set, docs |
| ML + Model Evaluation + Power BI | Training pipeline, evaluation metrics, Power BI dashboard |
| GenAI + Backend + Frontend + Integration | LLM prompting, Node backend, React frontend, end-to-end integration |

Each module (ml-service, backend, frontend) is independently runnable and
testable, so team members aren't blocked on each other during development.
