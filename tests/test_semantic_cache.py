"""Contract tests for cache.semantic_cache.SemanticCache (task T05)."""

import time


def _api():
    from fin_agent.cache.semantic_cache import SemanticCache

    return SemanticCache


def test_exact_and_similar_query_hit_within_same_scope(fake_embedder):
    SemanticCache = _api()
    cache = SemanticCache(embedder=fake_embedder, threshold=0.85, ttl_seconds=60)
    cache.set("What was NVIDIA revenue growth?", '{"answer": "126%"}', scope_key="NVDA:2024")
    assert (
        cache.get("What was NVIDIA revenue growth?", scope_key="NVDA:2024") == '{"answer": "126%"}'
    )
    assert cache.get("Tell me NVIDIA revenue growth", scope_key="NVDA:2024") == '{"answer": "126%"}'


def test_different_scope_key_never_hits(fake_embedder):
    SemanticCache = _api()
    cache = SemanticCache(embedder=fake_embedder, threshold=0.80, ttl_seconds=60)
    cache.set("What was revenue growth?", '{"answer": "NVDA"}', scope_key="NVDA:2024")
    assert cache.get("What was revenue growth?", scope_key="AAPL:2024") is None
    assert cache.get("What was revenue growth?", scope_key="NVDA:2023") is None


def test_dissimilar_query_misses(fake_embedder):
    SemanticCache = _api()
    cache = SemanticCache(embedder=fake_embedder, threshold=0.90, ttl_seconds=60)
    cache.set("NVIDIA GPU supply chain risk", '{"answer": "risk"}', scope_key="NVDA:2024")
    assert cache.get("Microsoft Azure cloud cash debt", scope_key="NVDA:2024") is None


def test_expired_entry_misses(fake_embedder):
    SemanticCache = _api()
    cache = SemanticCache(embedder=fake_embedder, threshold=0.85, ttl_seconds=0.05)
    cache.set("NVIDIA revenue growth", '{"answer": "ok"}', scope_key="NVDA:2024")
    time.sleep(0.08)
    assert cache.get("NVIDIA revenue growth", scope_key="NVDA:2024") is None


def test_clear_empties_cache(fake_embedder):
    SemanticCache = _api()
    cache = SemanticCache(embedder=fake_embedder, threshold=0.85, ttl_seconds=60)
    cache.set("NVIDIA revenue growth", '{"answer": "ok"}', scope_key="NVDA:2024")
    cache.clear()
    assert cache.get("NVIDIA revenue growth", scope_key="NVDA:2024") is None


def test_semantic_cache_evicts_oldest_when_max_entries_reached() -> None:
    from fin_agent.cache.semantic_cache import SemanticCache
    from fin_agent.retrieval.embedder import FakeEmbedder

    cache = SemanticCache(embedder=FakeEmbedder(), threshold=0.95, max_entries=2)
    cache.set("q1", '{"a": 1}', scope_key="NVDA:2024")
    cache.set("q2", '{"a": 2}', scope_key="AAPL:2024")
    cache.set("q3", '{"a": 3}', scope_key="MSFT:2024")

    assert cache.get("q1", scope_key="NVDA:2024") is None
    assert cache.get("q2", scope_key="AAPL:2024") == '{"a": 2}'
    assert cache.get("q3", scope_key="MSFT:2024") == '{"a": 3}'
