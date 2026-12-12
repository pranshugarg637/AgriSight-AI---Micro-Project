"""
Central configuration for the ML service.
All tunables are loaded from environment variables so nothing is hardcoded
into application logic (per project requirement: thresholds must be configurable).
"""
from __future__ import annotations

import os
from pathlib import Path
from functools import lru_cache

from dotenv import load_dotenv

# Load .env from project root if present
_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_ROOT / ".env")


def _get_float(name: str, default: float) -> float:
    val = os.getenv(name)
    return float(val) if val not in (None, "") else default


def _get_int(name: str, default: int) -> int:
    val = os.getenv(name)
    return int(val) if val not in (None, "") else default


class Settings:
    # --- Environment / service boundary ---
    ENV: str = os.getenv("ENV", "development")
    ML_INTERNAL_TOKEN: str = os.getenv("ML_INTERNAL_TOKEN", "")

    # --- Paths ---
    PROJECT_ROOT: Path = _ROOT
    MODEL_PATH: Path = Path(os.getenv("MODEL_PATH", str(_ROOT / "models" / "plant_disease_model.pt")))
    MODEL_CONFIG_PATH: Path = Path(os.getenv("MODEL_CONFIG_PATH", str(_ROOT / "models" / "model_config.json")))
    CLASS_NAMES_PATH: Path = Path(os.getenv("CLASS_NAMES_PATH", str(_ROOT / "models" / "class_names.json")))
    DATASET_PATH: Path = Path(os.getenv("DATASET_PATH", str(_ROOT / "data" / "plantvillage")))
    VECTOR_DB_PATH: Path = Path(os.getenv("VECTOR_DB_PATH", str(_ROOT / "data" / "vector_db")))
    KNOWLEDGE_BASE_PATH: Path = Path(os.getenv("KNOWLEDGE_BASE_PATH", str(_ROOT / "knowledge_base" / "documents")))
    PREDICTIONS_LOG_PATH: Path = Path(os.getenv("PREDICTIONS_LOG_PATH", str(_ROOT / "data" / "predictions_log.jsonl")))
    GRADCAM_OUTPUT_PATH: Path = Path(os.getenv("GRADCAM_OUTPUT_PATH", str(_ROOT / "data" / "gradcam_outputs")))

    # --- Confidence thresholds (USP 1) ---
    HIGH_CONFIDENCE_THRESHOLD: float = _get_float("HIGH_CONFIDENCE_THRESHOLD", 0.80)
    LOW_CONFIDENCE_THRESHOLD: float = _get_float("LOW_CONFIDENCE_THRESHOLD", 0.60)

    # --- Differential diagnosis ---
    MAX_DIFFERENTIAL_ALTERNATIVES: int = _get_int("MAX_DIFFERENTIAL_ALTERNATIVES", 2)
    DIFFERENTIAL_MIN_SHARE: float = _get_float("DIFFERENTIAL_MIN_SHARE", 0.10)  # min prob to be shown as alt

    # --- RAG ---
    RAG_TOP_K: int = _get_int("RAG_TOP_K", 5)
    RAG_MIN_RELEVANCE_SCORE: float = _get_float("RAG_MIN_RELEVANCE_SCORE", 0.35)
    EMBEDDING_MODEL: str = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
    CHUNK_SIZE: int = _get_int("CHUNK_SIZE", 800)
    CHUNK_OVERLAP: int = _get_int("CHUNK_OVERLAP", 120)

    # --- Languages / translation (Step 2) ---
    SUPPORTED_LANGUAGES: tuple = tuple(
        x.strip() for x in os.getenv("SUPPORTED_LANGUAGES", "en,hi").split(",") if x.strip()
    )
    TRANSLATION_BACKEND: str = os.getenv("TRANSLATION_BACKEND", "indictrans2")
    TRANSLATION_DEVICE: str = os.getenv("TRANSLATION_DEVICE", "cpu")
    INDICTRANS2_EN_INDIC_MODEL: str = os.getenv("INDICTRANS2_EN_INDIC_MODEL", "ai4bharat/indictrans2-en-indic-dist-200M")
    INDICTRANS2_INDIC_EN_MODEL: str = os.getenv("INDICTRANS2_INDIC_EN_MODEL", "ai4bharat/indictrans2-indic-en-dist-200M")
    BHASHINI_USER_ID: str = os.getenv("BHASHINI_USER_ID", "")
    BHASHINI_API_KEY: str = os.getenv("BHASHINI_API_KEY", "")
    BHASHINI_PIPELINE_ID: str = os.getenv("BHASHINI_PIPELINE_ID", "64392f96daac500b55c543cd")

    # --- Diagnosis quality (Step 5) ---
    QUESTIONS_PATH: Path = Path(os.getenv("QUESTIONS_PATH", str(_ROOT / "knowledge_base" / "questions")))
    REFINE_MARGIN: float = _get_float("REFINE_MARGIN", 0.30)  # top-2 gap below which questions are offered
    RAG_RETRIEVAL_MODE: str = os.getenv("RAG_RETRIEVAL_MODE", "hybrid")  # hybrid | embedding
    RAG_HYBRID_ALPHA: float = _get_float("RAG_HYBRID_ALPHA", 0.6)  # weight of embedding score in ranking
    RAG_RERANKER: str = os.getenv("RAG_RERANKER", "none")  # none | cross-encoder
    RAG_RERANKER_MODEL: str = os.getenv("RAG_RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")
    FAITHFULNESS_BACKEND: str = os.getenv("FAITHFULNESS_BACKEND", "nli")  # nli | none
    FAITHFULNESS_MODEL: str = os.getenv("FAITHFULNESS_MODEL", "cross-encoder/nli-deberta-v3-small")
    FAITHFULNESS_MIN_ENTAILMENT: float = _get_float("FAITHFULNESS_MIN_ENTAILMENT", 0.5)
    FAITHFULNESS_ACTION: str = os.getenv("FAITHFULNESS_ACTION", "remove")  # remove | flag

    # --- LLM (Ollama) ---
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "ollama")
    OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "llama3.2")
    LLM_TIMEOUT_SECONDS: int = _get_int("LLM_TIMEOUT_SECONDS", 60)
    LLM_TEMPERATURE: float = _get_float("LLM_TEMPERATURE", 0.2)
    # Trust-first answers (docs/evaluation.md §10): structured claims with
    # evidence ids, diagnosis-controlled advice, source tiers, number/chemical
    # guard, per-claim verification. false = the v2 free-text explanation.
    TRUST_FIRST_ENABLED: bool = os.getenv("TRUST_FIRST_ENABLED", "true").lower() in ("1", "true", "yes")
    TRUST_MIN_TIER2_SOURCES: int = _get_int("TRUST_MIN_TIER2_SOURCES", 2)
    # Hindi/other translations are back-translated and checked (numbers, chemical names, NLI).
    TRANSLATION_FIDELITY_CHECK: bool = os.getenv("TRANSLATION_FIDELITY_CHECK", "true").lower() in ("1", "true", "yes")

    # --- Image validation ---
    MAX_IMAGE_SIZE_MB: float = _get_float("MAX_IMAGE_SIZE_MB", 8.0)
    MIN_IMAGE_DIMENSION: int = _get_int("MIN_IMAGE_DIMENSION", 64)
    ALLOWED_IMAGE_TYPES: tuple = ("image/jpeg", "image/png", "image/webp")
    BLUR_VARIANCE_THRESHOLD: float = _get_float("BLUR_VARIANCE_THRESHOLD", 25.0)

    # --- Training ---
    IMAGE_SIZE: int = _get_int("IMAGE_SIZE", 224)
    BATCH_SIZE: int = _get_int("BATCH_SIZE", 32)
    NUM_EPOCHS: int = _get_int("NUM_EPOCHS", 15)
    LEARNING_RATE: float = _get_float("LEARNING_RATE", 1e-3)
    EARLY_STOPPING_PATIENCE: int = _get_int("EARLY_STOPPING_PATIENCE", 4)
    VAL_SPLIT: float = _get_float("VAL_SPLIT", 0.15)
    TEST_SPLIT: float = _get_float("TEST_SPLIT", 0.15)
    BACKBONE: str = os.getenv("BACKBONE", "mobilenet_v2")
    MODEL_VERSION: str = os.getenv("MODEL_VERSION", "1.0.0")

    # --- Lesion segmentation (optional add-on; see docs/segmentation.md) ---
    # Only activates when SEG_MODEL_PATH + SEG_CONFIG_PATH exist. The classifier
    # above is unaffected either way.
    SEGMENTATION_ENABLED: bool = os.getenv("SEGMENTATION_ENABLED", "true").strip().lower() in ("1", "true", "yes", "on")
    SEG_DATASET_PATH: Path = Path(os.getenv("SEG_DATASET_PATH", str(_ROOT / "data" / "segmentation")))
    SEG_MODEL_PATH: Path = Path(os.getenv("SEG_MODEL_PATH", str(_ROOT / "models" / "lesion_seg_model.pt")))
    SEG_CONFIG_PATH: Path = Path(os.getenv("SEG_CONFIG_PATH", str(_ROOT / "models" / "lesion_seg_config.json")))
    SEG_IMAGE_SIZE: int = _get_int("SEG_IMAGE_SIZE", 256)
    SEG_THRESHOLD: float = _get_float("SEG_THRESHOLD", 0.5)
    SEG_BATCH_SIZE: int = _get_int("SEG_BATCH_SIZE", 8)
    SEG_NUM_EPOCHS: int = _get_int("SEG_NUM_EPOCHS", 15)
    SEG_LEARNING_RATE: float = _get_float("SEG_LEARNING_RATE", 1e-3)
    SEG_EARLY_STOPPING_PATIENCE: int = _get_int("SEG_EARLY_STOPPING_PATIENCE", 4)
    SEG_MODEL_VERSION: str = os.getenv("SEG_MODEL_VERSION", "1.0.0")
    # Architecture: "unet_mobilenetv2" (original) or "attn_resunet" (attention ResNet U-Net)
    SEG_ARCH: str = os.getenv("SEG_ARCH", "unet_mobilenetv2")
    SEG_ENCODER: str = os.getenv("SEG_ENCODER", "resnet34")  # attn_resunet only
    # Own split for segmentation: 80 / 10 / 10 (train / val / test). The classifier keeps VAL_SPLIT/TEST_SPLIT.
    SEG_VAL_SPLIT: float = _get_float("SEG_VAL_SPLIT", 0.10)
    SEG_TEST_SPLIT: float = _get_float("SEG_TEST_SPLIT", 0.10)
    # Overfitting control
    SEG_WEIGHT_DECAY: float = _get_float("SEG_WEIGHT_DECAY", 1e-4)    # AdamW decoupled weight decay (L2-style)
    SEG_L1_LAMBDA: float = _get_float("SEG_L1_LAMBDA", 0.0)           # explicit L1 penalty on conv weights; 0 = off
    SEG_GRAD_CLIP: float = _get_float("SEG_GRAD_CLIP", 1.0)           # max grad norm; 0 = off
    SEG_DECODER_DROPOUT: float = _get_float("SEG_DECODER_DROPOUT", 0.2)  # attn_resunet only
    SEG_HEAD_DROPOUT: float = _get_float("SEG_HEAD_DROPOUT", 0.1)        # attn_resunet only
    SEG_ASPP_DROPOUT: float = _get_float("SEG_ASPP_DROPOUT", 0.3)        # attn_resunet only
    SEG_ASPP_RATES: str = os.getenv("SEG_ASPP_RATES", "6,12,18")         # attn_resunet only
    SEG_LOSS: str = os.getenv("SEG_LOSS", "bce_dice")                    # or "bce_focal_tversky"
    # Severity bands (percent of estimated leaf area that is lesion)
    SEG_SEVERITY_MILD_MAX: float = _get_float("SEG_SEVERITY_MILD_MAX", 10.0)
    SEG_SEVERITY_MODERATE_MAX: float = _get_float("SEG_SEVERITY_MODERATE_MAX", 25.0)
    # Below this share of the image, the leaf-area estimate is too unreliable to report a %
    SEG_MIN_LEAF_FRACTION: float = _get_float("SEG_MIN_LEAF_FRACTION", 0.05)


@lru_cache
def get_settings() -> "Settings":
    return Settings()
