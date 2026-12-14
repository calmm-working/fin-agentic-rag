"""Core retrieval data models and Embedder/Reranker protocols."""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, Field

from fin_agent.ingestion.models import FilingChunk


class RetrievedChunk(BaseModel):
    """A retrieved filing chunk paired with a non-negative relevance score."""

    chunk: FilingChunk
    score: float = Field(ge=0.0)


class Embedder(Protocol):
    """Protocol for dense text embedding models."""

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class Reranker(Protocol):
    """Protocol for cross-encoder rerankers."""

    def rerank(
        self, query: str, items: list[RetrievedChunk], top_k: int
    ) -> list[RetrievedChunk]: ...
