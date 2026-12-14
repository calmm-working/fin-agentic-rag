"""Scope-aware semantic cache using dense embeddings and cosine similarity."""

from __future__ import annotations

import math
import threading
import time

from pydantic import BaseModel

from fin_agent.retrieval.base import Embedder


class CacheEntry(BaseModel):
    """Single cached response scoped to a specific entity/year key."""

    query: str
    scope_key: str  # e.g. "NVDA:2024" or "ALL" — different scopes never hit
    response_json: str
    created_at: float


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class SemanticCache:
    """In-memory semantic cache partitioned by `scope_key` with TTL expiration."""

    def __init__(
        self,
        embedder: Embedder,
        threshold: float = 0.92,
        ttl_seconds: float = 3600,
        max_entries: int = 1000,
    ) -> None:
        self.embedder = embedder
        self.threshold = threshold
        self.ttl_seconds = ttl_seconds
        self.max_entries = max(1, max_entries)
        self._lock = threading.Lock()
        self._buckets: dict[str, list[tuple[CacheEntry, list[float]]]] = {}

    def _total_entries(self) -> int:
        return sum(len(b) for b in self._buckets.values())

    def _evict_oldest_if_needed(self) -> None:
        while self._total_entries() >= self.max_entries:
            oldest_scope: str | None = None
            oldest_idx = -1
            oldest_ts = float("inf")
            for scope, bucket in self._buckets.items():
                for idx, (entry, _vec) in enumerate(bucket):
                    if entry.created_at < oldest_ts:
                        oldest_ts = entry.created_at
                        oldest_scope = scope
                        oldest_idx = idx
            if oldest_scope is None:
                break
            self._buckets[oldest_scope].pop(oldest_idx)
            if not self._buckets[oldest_scope]:
                self._buckets.pop(oldest_scope, None)

    def _prune_expired(self, scope_key: str, now: float) -> list[tuple[CacheEntry, list[float]]]:
        bucket = self._buckets.get(scope_key)
        if not bucket:
            return []
        alive = [
            (entry, vec) for entry, vec in bucket if (now - entry.created_at) <= self.ttl_seconds
        ]
        if alive:
            self._buckets[scope_key] = alive
        else:
            self._buckets.pop(scope_key, None)
        return alive

    def get(self, query: str, scope_key: str = "ALL") -> str | None:
        """Return cached `response_json` if a fresh entry in `scope_key` meets `threshold`."""
        with self._lock:
            now = time.monotonic()
            alive = self._prune_expired(scope_key, now)
            if not alive:
                return None

            normalized_query = query.strip().lower()
            for entry, _vec in reversed(alive):
                if entry.query.strip().lower() == normalized_query:
                    return entry.response_json

            snapshot = list(alive)

        query_vec = self.embedder.embed([query])[0]
        best_sim = -1.0
        best_response: str | None = None
        for entry, vec in snapshot:
            sim = _cosine_similarity(query_vec, vec)
            if sim > best_sim:
                best_sim = sim
                best_response = entry.response_json

        if best_sim >= self.threshold:
            return best_response
        return None

    def set(self, query: str, response_json: str, scope_key: str = "ALL") -> None:
        """Store `response_json` under `scope_key` with its query embedding."""
        vec = self.embedder.embed([query])[0]
        with self._lock:
            now = time.monotonic()
            self._prune_expired(scope_key, now)
            self._evict_oldest_if_needed()
            entry = CacheEntry(
                query=query,
                scope_key=scope_key,
                response_json=response_json,
                created_at=now,
            )
            self._buckets.setdefault(scope_key, []).append((entry, vec))

    def clear(self) -> None:
        """Remove all cached entries across all scopes."""
        with self._lock:
            self._buckets.clear()
