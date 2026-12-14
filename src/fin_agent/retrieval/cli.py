"""CLI entry point to embed `chunks.jsonl` and build Qdrant + BM25 indices.

Usage:
    uv run python -m fin_agent.retrieval.cli
"""

from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path

from fin_agent.config import get_settings
from fin_agent.ingestion.models import FilingChunk
from fin_agent.retrieval.embedder import HFEmbedder
from fin_agent.retrieval.hybrid_store import HybridRetriever

logger = logging.getLogger(__name__)


def load_chunks_jsonl(chunks_path: Path) -> list[FilingChunk]:
    """Load FilingChunk records from a JSONL file."""
    if not chunks_path.exists():
        raise FileNotFoundError(f"Chunks file not found at {chunks_path}. Run `ingest` first.")
    chunks: list[FilingChunk] = []
    for line in chunks_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            chunks.append(FilingChunk.model_validate_json(line))
    return chunks


def build_index(
    chunks_path: Path,
    index_dir: Path,
    embed_model: str,
) -> int:
    """Embed all chunks and write fresh Qdrant + BM25 indices to `index_dir`."""
    chunks = load_chunks_jsonl(chunks_path)
    if not chunks:
        raise ValueError(f"No chunks found in {chunks_path}.")

    qdrant_dir = index_dir / "qdrant"
    bm25_path = index_dir / "bm25.pkl"

    # Rebuild cleanly so repeated `make index` runs are idempotent.
    if qdrant_dir.exists():
        shutil.rmtree(qdrant_dir)
    if bm25_path.exists():
        bm25_path.unlink()

    t0 = time.perf_counter()
    embedder = HFEmbedder(model_name=embed_model)
    store = HybridRetriever(
        embedder=embedder,
        qdrant_path=qdrant_dir,
        bm25_path=bm25_path,
    )
    try:
        store.add(chunks)
    finally:
        store.close()

    elapsed = time.perf_counter() - t0
    logger.info(
        "Indexed %d chunks into %s and %s in %.2fs",
        len(chunks),
        qdrant_dir,
        bm25_path,
        elapsed,
    )
    return len(chunks)


def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    chunks_path = settings.data_dir / "processed" / "chunks.jsonl"
    build_index(
        chunks_path=chunks_path,
        index_dir=settings.index_dir,
        embed_model=settings.hf_embed_model,
    )


if __name__ == "__main__":
    main()
