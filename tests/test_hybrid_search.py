"""Contract tests for retrieval.hybrid_store.HybridRetriever (task T04)."""


def _api():
    from fin_agent.retrieval.hybrid_store import HybridRetriever

    return HybridRetriever


def _seed(fake_embedder, make_chunk, reranker=None):
    HybridRetriever = _api()
    store = HybridRetriever(embedder=fake_embedder, reranker=reranker)
    store.add(
        [
            make_chunk(
                "NVDA_2024_item_1a_risks::0000",
                "NVIDIA faces GPU supply chain concentration risk with foundry partners.",
                ticker="NVDA",
                fiscal_year=2024,
            ),
            make_chunk(
                "NVDA_2023_item_7_mda::0000",
                "NVIDIA data center GPU revenue growth accelerated in fiscal 2023.",
                ticker="NVDA",
                fiscal_year=2023,
                section="item_7_mda",
            ),
            make_chunk(
                "AAPL_2024_item_1a_risks::0000",
                "Apple faces supply chain risk for iPhone assembly.",
                ticker="AAPL",
                fiscal_year=2024,
            ),
            make_chunk(
                "MSFT_2024_item_7_mda::0000",
                "Microsoft Azure cloud revenue growth drove operating income higher.",
                ticker="MSFT",
                fiscal_year=2024,
                section="item_7_mda",
            ),
        ]
    )
    return store


def test_filters_by_ticker_and_fiscal_year(fake_embedder, make_chunk):
    store = _seed(fake_embedder, make_chunk)
    res = store.search("supply chain risk", k=5, ticker="NVDA", fiscal_year=2024)
    assert res
    assert all(r.chunk.ticker == "NVDA" and r.chunk.fiscal_year == 2024 for r in res)


def test_ranks_relevant_chunk_first(fake_embedder, make_chunk):
    store = _seed(fake_embedder, make_chunk)
    res = store.search("Microsoft Azure cloud revenue growth", k=3)
    assert res[0].chunk.ticker == "MSFT"


def test_respects_k(fake_embedder, make_chunk):
    store = _seed(fake_embedder, make_chunk)
    res = store.search("supply chain revenue", k=2)
    assert len(res) == 2


def test_reranker_is_invoked_when_enabled(fake_embedder, make_chunk):
    called = {"count": 0}

    class _ReverseReranker:
        def rerank(self, query, items, top_k):
            called["count"] += 1
            return list(reversed(items))[:top_k]

    store = _seed(fake_embedder, make_chunk, reranker=_ReverseReranker())
    res = store.search("supply chain", k=2, use_rerank=True)
    assert called["count"] == 1
    assert len(res) == 2

    store.search("supply chain", k=2, use_rerank=False)
    assert called["count"] == 1
