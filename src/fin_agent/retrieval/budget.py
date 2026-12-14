"""Context token budgeting for retrieved 10-K chunks."""

from __future__ import annotations

import math

from fin_agent.retrieval.base import RetrievedChunk


def estimate_tokens(text: str, chars_per_token: float = 4.0) -> int:
    """Estimate token count using a simple character-to-token ratio."""
    if not text:
        return 0
    return math.ceil(len(text) / chars_per_token)


def _truncate_text(text: str, max_chars: int) -> str:
    """Truncate text to at most `max_chars`, preferring sentence then word boundaries."""
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text

    window = text[:max_chars]

    # Prefer ending on a complete sentence if it keeps at least half the budget.
    min_sentence_cut = max_chars // 2
    best_sent_end = -1
    for sep in (". ", "? ", "! ", "\n"):
        pos = window.rfind(sep)
        if pos >= min_sentence_cut:
            candidate_end = pos + (0 if sep == "\n" else 1)
            if candidate_end > best_sent_end:
                best_sent_end = candidate_end
    if best_sent_end > 0:
        return window[:best_sent_end].rstrip()

    # Fall back to last word boundary.
    last_space = window.rfind(" ")
    if last_space > 0:
        return window[:last_space].rstrip()

    return window.rstrip()


def apply_token_budget(
    items: list[RetrievedChunk],
    max_tokens: int,
    chars_per_token: float = 4.0,
) -> list[RetrievedChunk]:
    """Keep top-ranked chunks whose estimated total tokens stay within `max_tokens`.

    Preserves input priority order without mutating input chunks. If the first chunk
    alone exceeds `max_tokens`, its text is truncated cleanly to fit the budget.
    """
    if not items or max_tokens <= 0:
        return []
    if chars_per_token <= 0:
        raise ValueError("chars_per_token must be positive.")

    kept: list[RetrievedChunk] = []
    used_tokens = 0
    max_chars_total = int(max_tokens * chars_per_token)

    for item in items:
        chunk_tokens = estimate_tokens(item.chunk.text, chars_per_token=chars_per_token)
        if used_tokens + chunk_tokens <= max_tokens:
            kept.append(item)
            used_tokens += chunk_tokens
            continue

        if not kept:
            truncated_text = _truncate_text(item.chunk.text, max_chars=max_chars_total)
            if truncated_text:
                new_chunk = item.chunk.model_copy(update={"text": truncated_text})
                kept.append(RetrievedChunk(chunk=new_chunk, score=item.score))
        break

    return kept
