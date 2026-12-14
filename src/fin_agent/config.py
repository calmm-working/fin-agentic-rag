"""Application settings loaded from environment variables and `.env`."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for fin-agentic-rag."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # API & SEC EDGAR credentials
    gemini_api_key: str = ""
    sec_user_agent: str = ""

    # Gemini models (read from env; never hard-code legacy model names)
    gen_model: str = "gemini-4-hydrogen"
    light_model: str = "gemini-3.5-flash-lite"
    judge_model: str = "gemini-4-neon"
    decision_model: str = "gemini-decision-1"

    # Local Hugging Face models (PyTorch / sentence-transformers)
    hf_embed_model: str = "BAAI/bge-small-en-v1.5"
    hf_rerank_model: str = "BAAI/bge-reranker-base"

    # Filesystem paths
    data_dir: Path = Path("data")
    db_path: Path = Path("data/processed/financials.db")
    index_dir: Path = Path("data/index")
    trace_log_path: Path = Path("data/traces/spans.jsonl")

    # Optional Langfuse observability
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = ""

    # Logging
    log_level: str = "INFO"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
