"""High-level FinAgentService wiring config YAML, tools (Direct/MCP), LLMs, cache, and tracer."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

from fin_agent.agent.graph import FinAgent, ToolExecutor
from fin_agent.agent.models import AgentResponse
from fin_agent.cache.semantic_cache import SemanticCache
from fin_agent.config import Settings, get_settings
from fin_agent.llm.base import LLMClient
from fin_agent.llm.gemini import GeminiClient
from fin_agent.mcp_server.client import DirectToolExecutor, MCPToolExecutor
from fin_agent.mcp_server.server import create_mcp_server
from fin_agent.observability.tracer import Tracer
from fin_agent.retrieval.embedder import HFEmbedder
from fin_agent.retrieval.hybrid_store import HybridRetriever
from fin_agent.retrieval.reranker import HFReranker
from fin_agent.sql.executor import SQLExecutor

logger = logging.getLogger(__name__)


def load_agent_config(config_path: str | Path) -> dict[str, Any]:
    """Load a YAML version config (`configs/v1_baseline.yaml`, `v2_agentic.yaml`, etc.)."""
    path = Path(config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


class FinAgentService:
    """Single entry point used by FastAPI, Streamlit UI, and the evaluation harness."""

    def __init__(
        self,
        agent: FinAgent,
        sql_executor: SQLExecutor | None = None,
        retriever: HybridRetriever | None = None,
        config: dict[str, Any] | None = None,
    ) -> None:
        self.agent = agent
        self._sql_executor = sql_executor
        self._retriever = retriever
        self.config = config or {}

    @classmethod
    def from_config(
        cls,
        config_path: str | Path,
        *,
        settings: Settings | None = None,
        light_llm: LLMClient | None = None,
        gen_llm: LLMClient | None = None,
    ) -> FinAgentService:
        """Instantiate a fully wired FinAgentService from a YAML config and Settings."""
        cfg = load_agent_config(config_path)
        app_settings = settings or get_settings()

        agent_cfg = cfg.get("agent", {})
        retrieval_cfg = cfg.get("retrieval", {})
        opt_cfg = cfg.get("optimization", {})
        gen_cfg = cfg.get("generation", {})

        mode = agent_cfg.get("mode", "agentic")
        use_mcp = bool(agent_cfg.get("use_mcp", False))
        max_steps = int(agent_cfg.get("max_steps", 4))

        use_bm25 = bool(retrieval_cfg.get("hybrid_bm25", True))
        use_rerank = bool(retrieval_cfg.get("use_rerank", True))
        retrieval_k = int(retrieval_cfg.get("k", 5))
        max_context_tokens = int(retrieval_cfg.get("max_context_tokens", 2500))

        model_routing = bool(opt_cfg.get("model_routing", False))
        use_cache = bool(opt_cfg.get("semantic_cache", False))
        cache_threshold = float(opt_cfg.get("cache_threshold", 0.92))
        cache_ttl = float(opt_cfg.get("cache_ttl_seconds", 3600))
        temperature = float(gen_cfg.get("temperature", 0.0))

        sql_executor = SQLExecutor(db_path=app_settings.db_path)
        embedder = HFEmbedder(model_name=app_settings.hf_embed_model)
        reranker = HFReranker(model_name=app_settings.hf_rerank_model) if use_rerank else None
        retriever = HybridRetriever(
            embedder=embedder,
            reranker=reranker,
            qdrant_path=app_settings.index_dir / "qdrant",
            bm25_path=app_settings.index_dir / "bm25.pkl",
        )

        tools: ToolExecutor
        if use_mcp:
            server = create_mcp_server(
                sql_executor=sql_executor,
                retriever=retriever,
                use_rerank=use_rerank,
                use_bm25=use_bm25,
            )
            tools = MCPToolExecutor(server)
        else:
            tools = DirectToolExecutor(
                sql_executor=sql_executor,
                retriever=retriever,
                use_rerank=use_rerank,
                use_bm25=use_bm25,
            )

        resolved_gen = gen_llm or GeminiClient(
            model=app_settings.gen_model,
            api_key=app_settings.gemini_api_key,
        )
        if light_llm is not None:
            resolved_light = light_llm
        elif model_routing:
            resolved_light = GeminiClient(
                model=app_settings.light_model,
                api_key=app_settings.gemini_api_key,
            )
        else:
            resolved_light = resolved_gen

        cache = (
            SemanticCache(embedder=embedder, threshold=cache_threshold, ttl_seconds=cache_ttl)
            if use_cache
            else None
        )
        tracer = Tracer.from_settings()

        agent = FinAgent(
            light_llm=resolved_light,
            gen_llm=resolved_gen,
            tools=tools,
            cache=cache,
            max_steps=max_steps,
            max_context_tokens=max_context_tokens,
            mode=mode,
            retrieval_k=retrieval_k,
            temperature=temperature,
            tracer=tracer,
        )
        return cls(agent=agent, sql_executor=sql_executor, retriever=retriever, config=cfg)

    def ask(self, question: str) -> AgentResponse:
        """Answer a financial question using the configured FinAgent."""
        return self.agent.ask(question)

    def ask_stream(self, question: str) -> Iterator[tuple[str, Any]]:
        """Stream per-node TraceSpans and the final AgentResponse from LangGraph."""
        return self.agent.ask_stream(question)

    def list_companies(self) -> list[dict[str, Any]]:
        """Return available companies and fiscal years from financials.db (read-only)."""
        if self._sql_executor is None:
            return []
        res = self._sql_executor.execute(
            "SELECT c.ticker, c.name, MIN(a.fiscal_year) AS min_fy, "
            "MAX(a.fiscal_year) AS max_fy, COUNT(a.fiscal_year) AS years "
            "FROM companies c LEFT JOIN annual_financials a ON c.ticker = a.ticker "
            "GROUP BY c.ticker, c.name ORDER BY c.ticker"
        )
        cols = res["columns"]
        return [dict(zip(cols, row, strict=True)) for row in res["rows"]]

    def health(self) -> dict[str, Any]:
        """Return lightweight service readiness info."""
        return {
            "status": "ok",
            "version": self.config.get("version", "custom"),
            "mode": self.agent.mode,
            "cache_enabled": self.agent.cache is not None,
        }

    def close(self) -> None:
        """Release underlying vector store resources."""
        if self._retriever is not None:
            self._retriever.close()
