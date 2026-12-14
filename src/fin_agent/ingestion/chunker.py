"""Paragraph-aware text chunker producing deterministic FilingChunk objects."""

from __future__ import annotations

import re

from fin_agent.ingestion.models import FilingChunk

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _split_long_paragraph(paragraph: str, max_chars: int) -> list[str]:
    """Split an oversized paragraph on sentence boundaries, falling back to word cuts."""
    if len(paragraph) <= max_chars:
        return [paragraph]

    sentences = _SENTENCE_SPLIT_RE.split(paragraph)
    pieces: list[str] = []
    current = ""

    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue
        if len(sent) > max_chars:
            if current:
                pieces.append(current)
                current = ""
            # Hard-split very long sentence on word boundaries
            words = sent.split()
            buf = ""
            for word in words:
                candidate = f"{buf} {word}".strip() if buf else word
                if len(candidate) <= max_chars:
                    buf = candidate
                else:
                    if buf:
                        pieces.append(buf)
                    buf = word[:max_chars]
            if buf:
                pieces.append(buf)
            continue

        candidate = f"{current} {sent}".strip() if current else sent
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                pieces.append(current)
            current = sent

    if current:
        pieces.append(current)
    return pieces


def _tail_overlap(text: str, overlap_chars: int) -> str:
    """Return roughly the last `overlap_chars` of `text`, aligned to a word boundary."""
    if overlap_chars <= 0 or not text:
        return ""
    if len(text) <= overlap_chars:
        return text
    snippet = text[-overlap_chars:]
    first_space = snippet.find(" ")
    if first_space != -1 and first_space < len(snippet) - 1:
        snippet = snippet[first_space + 1 :]
    return snippet.strip()


def chunk_text(
    text: str,
    max_chars: int = 1500,
    overlap_chars: int = 200,
) -> list[str]:
    """Split text into paragraph-aware chunks with deterministic overlap."""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive.")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars must satisfy 0 <= overlap_chars < max_chars.")

    raw_paragraphs = [p.strip() for p in re.split(r"\n{2,}", text.strip()) if p.strip()]
    if not raw_paragraphs:
        return []

    units: list[str] = []
    for para in raw_paragraphs:
        units.extend(_split_long_paragraph(para, max_chars=max_chars))

    chunks: list[str] = []
    current = ""

    for unit in units:
        if not current:
            current = unit
            continue
        candidate = f"{current}\n\n{unit}"
        if len(candidate) <= max_chars:
            current = candidate
        else:
            chunks.append(current)
            overlap = _tail_overlap(current, overlap_chars)
            if overlap and len(overlap) + 2 + len(unit) <= max_chars:
                current = f"{overlap}\n\n{unit}"
            else:
                current = unit

    if current.strip():
        chunks.append(current.strip())

    return [c for c in chunks if c.strip()]


def build_filing_chunks(
    ticker: str,
    fiscal_year: int,
    section: str,
    text: str,
    source_url: str,
    max_chars: int = 1500,
    overlap_chars: int = 200,
) -> list[FilingChunk]:
    """Chunk a 10-K section and assign deterministic `chunk_id`s."""
    pieces = chunk_text(text, max_chars=max_chars, overlap_chars=overlap_chars)
    ticker_upper = ticker.upper()
    return [
        FilingChunk(
            chunk_id=f"{ticker_upper}_{fiscal_year}_{section}::{idx:04d}",
            ticker=ticker_upper,
            fiscal_year=fiscal_year,
            section=section,
            text=piece,
            source_url=source_url,
        )
        for idx, piece in enumerate(pieces)
    ]
