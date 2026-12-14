"""Hybrid BM25 + Qdrant Vector Retriever with RRF fusion, metadata filters, and reranking."""

from __future__ import annotations

import logging
import pickle
import re
import uuid
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PointStruct,
    VectorParams,
)
from rank_bm25 import BM25Okapi

from fin_agent.ingestion.models import FilingChunk
from fin_agent.retrieval.base import Embedder, Reranker, RetrievedChunk

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _chunk_point_id(chunk_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_id))


class HybridRetriever:
    """Combines BM25 + Qdrant Vector search via Reciprocal Rank Fusion (RRF),
    with optional `ticker` / `fiscal_year` filters and cross-encoder reranking.
    """

    def __init__(
        self,
        embedder: Embedder,
        reranker: Reranker | None = None,
        rrf_k: int = 60,
        qdrant_path: str | Path | None = None,
        collection_name: str = "sec_filings",
        bm25_path: str | Path | None = None,
    ) -> None:
        self.embedder = embedder
        self.reranker = reranker
        self.rrf_k = rrf_k
        self.collection_name = collection_name
        self.bm25_path = Path(bm25_path) if bm25_path is not None else None

        if qdrant_path is None:
            self._client = QdrantClient(":memory:")
        else:
            q_path = Path(qdrant_path)
            q_path.mkdir(parents=True, exist_ok=True)
            self._client = QdrantClient(path=str(q_path))

        self._chunks: list[FilingChunk] = []
        self._chunk_by_id: dict[str, FilingChunk] = {}
        self._bm25: BM25Okapi | None = None

        if self.bm25_path is not None and self.bm25_path.exists():
            self._load_bm25(self.bm25_path)

    def _ensure_collection(self, vector_size: int) -> None:
        if not self._client.collection_exists(self.collection_name):
            self._client.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
            )

    def _rebuild_bm25(self) -> None:
        if not self._chunks:
            self._bm25 = None
            return
        tokenized = [_tokenize(c.text) for c in self._chunks]
        self._bm25 = BM25Okapi(tokenized)

    def _save_bm25(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "chunks": [c.model_dump() for c in self._chunks],
            "bm25": self._bm25,
        }
        with path.open("wb") as fh:
            pickle.dump(payload, fh)

    def _load_bm25(self, path: Path) -> None:
        with path.open("rb") as fh:
            payload = pickle.load(fh)
        self._chunks = [FilingChunk.model_validate(d) for d in payload.get("chunks", [])]
        self._chunk_by_id = {c.chunk_id: c for c in self._chunks}
        self._bm25 = payload.get("bm25")

    def add(self, chunks: list[FilingChunk], batch_size: int = 128) -> None:
        """Embed and index chunks into Qdrant and the local BM25 corpus."""
        if not chunks:
            return

        texts = [c.text for c in chunks]
        vectors = self.embedder.embed(texts)
        if not vectors:
            return
        self._ensure_collection(vector_size=len(vectors[0]))

        points: list[PointStruct] = [
            PointStruct(
                id=_chunk_point_id(chunk.chunk_id),
                vector=vec,
                payload=chunk.model_dump(),
            )
            for chunk, vec in zip(chunks, vectors, strict=True)
        ]

        for start in range(0, len(points), batch_size):
            self._client.upsert(
                collection_name=self.collection_name,
                points=points[start : start + batch_size],
            )

        for chunk in chunks:
            if chunk.chunk_id in self._chunk_by_id:
                idx = next(i for i, c in enumerate(self._chunks) if c.chunk_id == chunk.chunk_id)
                self._chunks[idx] = chunk
            else:
                self._chunks.append(chunk)
            self._chunk_by_id[chunk.chunk_id] = chunk

        self._rebuild_bm25()
        if self.bm25_path is not None:
            self._save_bm25(self.bm25_path)

    def _build_qdrant_filter(
        self,
        ticker: str | None,
        fiscal_year: int | None,
        section: str | None = None,
    ) -> Filter | None:
        conditions: list[FieldCondition] = []
        if ticker is not None:
            conditions.append(FieldCondition(key="ticker", match=MatchValue(value=ticker.upper())))
        if fiscal_year is not None:
            conditions.append(
                FieldCondition(key="fiscal_year", match=MatchValue(value=int(fiscal_year)))
            )
        if section is not None:
            conditions.append(FieldCondition(key="section", match=MatchValue(value=section)))
        return Filter(must=conditions) if conditions else None

    @staticmethod
    def _infer_section(query: str) -> str | None:
        """Infer a preferred 10-K section when the query explicitly names MD&A or Risk Factors."""
        low = query.lower()
        wants_mda = any(tok in low for tok in ("md&a", "mda", "item 7", "management's discussion"))
        wants_risk = any(tok in low for tok in ("item 1a", "risk factor"))
        if wants_mda and not wants_risk:
            return "item_7_mda"
        if wants_risk and not wants_mda:
            return "item_1a_risks"
        return None

    def _vector_search(
        self,
        query: str,
        limit: int,
        ticker: str | None,
        fiscal_year: int | None,
        section: str | None = None,
    ) -> list[tuple[FilingChunk, float]]:
        if not self._client.collection_exists(self.collection_name):
            return []
        query_vec = self.embedder.embed([query])[0]
        q_filter = self._build_qdrant_filter(
            ticker=ticker, fiscal_year=fiscal_year, section=section
        )
        response = self._client.query_points(
            collection_name=self.collection_name,
            query=query_vec,
            query_filter=q_filter,
            limit=limit,
            with_payload=True,
        )
        results: list[tuple[FilingChunk, float]] = []
        for point in response.points:
            if point.payload:
                chunk = FilingChunk.model_validate(point.payload)
                results.append((chunk, max(0.0, float(point.score))))
        return results

    def _bm25_search(
        self,
        query: str,
        limit: int,
        ticker: str | None,
        fiscal_year: int | None,
        section: str | None = None,
    ) -> list[tuple[FilingChunk, float]]:
        if self._bm25 is None or not self._chunks:
            return []
        q_tokens = _tokenize(query)
        if not q_tokens:
            return []

        scores = self._bm25.get_scores(q_tokens)
        ticker_upper = ticker.upper() if ticker is not None else None

        matched: list[tuple[FilingChunk, float]] = []
        for chunk, score in zip(self._chunks, scores, strict=True):
            if ticker_upper is not None and chunk.ticker != ticker_upper:
                continue
            if fiscal_year is not None and chunk.fiscal_year != int(fiscal_year):
                continue
            if section is not None and chunk.section != section:
                continue
            if score > 0.0:
                matched.append((chunk, float(score)))

        matched.sort(key=lambda pair: pair[1], reverse=True)
        return matched[:limit]

    def search(
        self,
        query: str,
        k: int = 5,
        ticker: str | None = None,
        fiscal_year: int | None = None,
        use_rerank: bool = True,
        use_bm25: bool = True,
        section: str | None = None,
    ) -> list[RetrievedChunk]:
        """Search filings using Vector + BM25 RRF fusion, metadata filters, and optional rerank."""
        if k <= 0 or not query.strip():
            return []

        effective_section = section or self._infer_section(query)
        candidate_k = max(k * 4, 20)
        vec_hits = self._vector_search(
            query=query,
            limit=candidate_k,
            ticker=ticker,
            fiscal_year=fiscal_year,
            section=effective_section,
        )
        if not vec_hits and effective_section is not None:
            effective_section = None
            vec_hits = self._vector_search(
                query=query, limit=candidate_k, ticker=ticker, fiscal_year=fiscal_year
            )

        if not use_bm25:
            candidates = [RetrievedChunk(chunk=c, score=s) for c, s in vec_hits]
        else:
            bm25_hits = self._bm25_search(
                query=query,
                limit=candidate_k,
                ticker=ticker,
                fiscal_year=fiscal_year,
                section=effective_section,
            )
            rrf_scores: dict[str, float] = {}
            chunk_map: dict[str, FilingChunk] = {}

            for rank, (chunk, _score) in enumerate(vec_hits, start=1):
                chunk_map[chunk.chunk_id] = chunk
                rrf_scores[chunk.chunk_id] = rrf_scores.get(chunk.chunk_id, 0.0) + 1.0 / (
                    self.rrf_k + rank
                )

            for rank, (chunk, _score) in enumerate(bm25_hits, start=1):
                chunk_map[chunk.chunk_id] = chunk
                rrf_scores[chunk.chunk_id] = rrf_scores.get(chunk.chunk_id, 0.0) + 1.0 / (
                    self.rrf_k + rank
                )

            ranked_ids = sorted(rrf_scores, key=lambda cid: rrf_scores[cid], reverse=True)
            candidates = [
                RetrievedChunk(chunk=chunk_map[cid], score=rrf_scores[cid]) for cid in ranked_ids
            ]

        if not candidates:
            return []

        if use_rerank and self.reranker is not None:
            pool = candidates[: max(k * 2, 10)]
            return self.reranker.rerank(query=query, items=pool, top_k=k)

        return candidates[:k]

    def close(self) -> None:
        """Close the underlying Qdrant client cleanly."""
        self._client.close()
