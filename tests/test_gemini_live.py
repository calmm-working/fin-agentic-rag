"""Live integration test for GeminiClient using Interactions API (task T06).

Excluded from `make check`; run explicitly with `./tasks.ps1 test-live`.
"""

from __future__ import annotations

import pytest

from fin_agent.config import get_settings
from fin_agent.llm.gemini import GeminiClient


@pytest.mark.live
def test_gemini_client_live_interactions_api() -> None:
    settings = get_settings()
    if not settings.gemini_api_key:
        pytest.skip("GEMINI_API_KEY is not configured in .env")

    client = GeminiClient(
        model=settings.light_model,
        api_key=settings.gemini_api_key,
        store=False,
    )
    response = client.generate(
        "Reply with exactly the single word: OK",
        temperature=0.0,
    )
    assert "ok" in response.text.lower()
    assert response.usage.input_tokens > 0
    assert response.usage.output_tokens > 0
    assert response.usage.latency_ms > 0.0
