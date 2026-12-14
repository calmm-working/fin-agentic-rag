"""Shared fixtures for fin-agentic-rag contract tests.

Contract tests import `fin_agent` modules INSIDE test functions so that missing modules only fail
tests of their own task instead of aborting pytest collection.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def root() -> Path:
    return ROOT


@pytest.fixture
def make_chunk():
    """Factory for FilingChunk objects with sensible defaults."""

    def _make(
        chunk_id: str = "NVDA_2024_item_1a_risks::0000",
        text: str = "Supply chain concentration is a material risk.",
        ticker: str = "NVDA",
        fiscal_year: int = 2024,
        section: str = "item_1a_risks",
        source_url: str = "https://www.sec.gov/Archives/edgar/data/1045810/example.htm",
    ):
        from fin_agent.ingestion.models import FilingChunk

        return FilingChunk(
            chunk_id=chunk_id,
            ticker=ticker,
            fiscal_year=fiscal_year,
            section=section,
            text=text,
            source_url=source_url,
        )

    return _make


@pytest.fixture
def fake_embedder():
    """Deterministic lightweight bag-of-words embedder for unit tests (0 network, 0 PyTorch)."""
    vocab = [
        "revenue",
        "income",
        "margin",
        "risk",
        "supply",
        "chain",
        "nvidia",
        "apple",
        "microsoft",
        "gpu",
        "iphone",
        "cloud",
        "azure",
        "growth",
        "cash",
        "debt",
    ]

    class _FakeEmbedder:
        def embed(self, texts: list[str]) -> list[list[float]]:
            vecs = []
            for t in texts:
                low = t.lower()
                v = [float(low.count(w)) for w in vocab]
                norm = sum(x * x for x in v) ** 0.5
                vecs.append([x / norm for x in v] if norm > 0 else [0.0] * len(vocab))
            return vecs

    return _FakeEmbedder()
