"""Tests for application Settings loading."""

from pathlib import Path

from fin_agent.config import Settings, get_settings


def test_settings_defaults(monkeypatch, tmp_path: Path) -> None:
    for var in (
        "GEMINI_API_KEY",
        "SEC_USER_AGENT",
        "GEN_MODEL",
        "LIGHT_MODEL",
        "JUDGE_MODEL",
        "DECISION_MODEL",
        "HF_EMBED_MODEL",
        "HF_RERANK_MODEL",
        "DATA_DIR",
        "DB_PATH",
        "INDEX_DIR",
        "TRACE_LOG_PATH",
        "LOG_LEVEL",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = Settings(_env_file=tmp_path / "missing.env")

    assert settings.gen_model == "gemini-4-hydrogen"
    assert settings.light_model == "gemini-3.5-flash-lite"
    assert settings.judge_model == "gemini-4-neon"
    assert settings.decision_model == "gemini-decision-1"
    assert settings.hf_embed_model == "BAAI/bge-small-en-v1.5"
    assert settings.hf_rerank_model == "BAAI/bge-reranker-base"
    assert settings.db_path == Path("data/processed/financials.db")
    assert settings.log_level == "INFO"


def test_settings_reads_env_file_and_ignores_extra(monkeypatch, tmp_path: Path) -> None:
    for var in ("GEMINI_API_KEY", "SEC_USER_AGENT", "GEN_MODEL", "LOG_LEVEL"):
        monkeypatch.delenv(var, raising=False)

    env_file = tmp_path / ".env"
    env_file.write_text(
        'GEMINI_API_KEY="test-key"\n'
        'SEC_USER_AGENT="FinAgenticRAG test@example.com"\n'
        "GEN_MODEL=custom-gen-model\n"
        "LOG_LEVEL=DEBUG\n"
        "UNKNOWN_EXTRA_VAR=ignored\n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file)

    assert settings.gemini_api_key == "test-key"
    assert settings.sec_user_agent == "FinAgenticRAG test@example.com"
    assert settings.gen_model == "custom-gen-model"
    assert settings.log_level == "DEBUG"


def test_env_var_overrides_env_file(monkeypatch, tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LIGHT_MODEL=from-file\n", encoding="utf-8")
    monkeypatch.setenv("LIGHT_MODEL", "from-env")

    settings = Settings(_env_file=env_file)

    assert settings.light_model == "from-env"


def test_get_settings_returns_cached_instance() -> None:
    get_settings.cache_clear()
    first = get_settings()
    second = get_settings()
    assert first is second
