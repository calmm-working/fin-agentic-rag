"""Cross-encoder rerankers: local Hugging Face (PyTorch) and deterministic FakeReranker."""

from __future__ import annotations

import logging
import math
import re
from typing import Any

from fin_agent.retrieval.base import RetrievedChunk

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


class FakeReranker:
    """Deterministic lexical-overlap reranker for offline unit tests (0 network, 0 PyTorch)."""

    def rerank(self, query: str, items: list[RetrievedChunk], top_k: int) -> list[RetrievedChunk]:
        if not items or top_k <= 0:
            return []
        q_tokens = set(_TOKEN_RE.findall(query.lower()))
        scored: list[RetrievedChunk] = []
        for item in items:
            doc_tokens = set(_TOKEN_RE.findall(item.chunk.text.lower()))
            overlap = len(q_tokens & doc_tokens)
            denom = max(len(q_tokens), 1)
            score = (overlap / denom) + 1e-4 * item.score
            scored.append(RetrievedChunk(chunk=item.chunk, score=max(0.0, score)))
        scored.sort(key=lambda r: r.score, reverse=True)
        return scored[:top_k]


class HFReranker:
    """Local Hugging Face CrossEncoder reranker (default: BAAI/bge-reranker-base)."""

    def __init__(
        self,
        model_name: str = "BAAI/bge-reranker-base",
        batch_size: int = 32,
        device: str | None = None,
    ) -> None:
        self.model_name = model_name
        self.batch_size = batch_size
        self.device = device
        self._model: Any | None = None

    def _get_model(self) -> Any:
        if self._model is None:
            from sentence_transformers import CrossEncoder

            logger.info("Loading Hugging Face reranker model: %s", self.model_name)
            self._model = CrossEncoder(self.model_name, device=self.device)
        return self._model

    def rerank(self, query: str, items: list[RetrievedChunk], top_k: int) -> list[RetrievedChunk]:
        if not items or top_k <= 0:
            return []
        model = self._get_model()
        pairs = [(query, item.chunk.text) for item in items]
        raw_scores = model.predict(
            pairs,
            batch_size=self.batch_size,
            show_progress_bar=False,
        )
        reranked = [
            RetrievedChunk(chunk=item.chunk, score=_sigmoid(float(raw)))
            for item, raw in zip(items, raw_scores, strict=True)
        ]
        reranked.sort(key=lambda r: r.score, reverse=True)
        return reranked[:top_k]
