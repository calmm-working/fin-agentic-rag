"""Contract tests for retrieval.budget.apply_token_budget (task T05)."""


def _api():
    from fin_agent.retrieval.base import RetrievedChunk
    from fin_agent.retrieval.budget import apply_token_budget

    return apply_token_budget, RetrievedChunk


def test_keeps_all_chunks_when_within_budget(make_chunk):
    apply_budget, RC = _api()
    items = [
        RC(chunk=make_chunk("a::0000", text="short text one"), score=0.9),
        RC(chunk=make_chunk("a::0001", text="short text two"), score=0.8),
    ]
    out = apply_budget(items, max_tokens=200, chars_per_token=4.0)
    assert len(out) == 2


def test_drops_lower_ranked_chunks_when_over_budget(make_chunk):
    apply_budget, RC = _api()
    items = [
        RC(chunk=make_chunk("a::0000", text="A" * 400), score=0.95),  # ~100 tokens
        RC(chunk=make_chunk("a::0001", text="B" * 400), score=0.85),  # ~100 tokens
        RC(chunk=make_chunk("a::0002", text="C" * 400), score=0.75),  # ~100 tokens
    ]
    out = apply_budget(items, max_tokens=220, chars_per_token=4.0)
    assert [r.chunk.chunk_id for r in out] == ["a::0000", "a::0001"]


def test_truncates_first_chunk_if_single_chunk_exceeds_budget(make_chunk):
    apply_budget, RC = _api()
    items = [RC(chunk=make_chunk("a::0000", text="word " * 400), score=0.9)]  # 2000 chars ~500 tok
    out = apply_budget(items, max_tokens=100, chars_per_token=4.0)
    assert len(out) == 1
    assert len(out[0].chunk.text) <= 400


def test_empty_input_returns_empty():
    apply_budget, _ = _api()
    assert apply_budget([], max_tokens=100) == []
