"""LLM faithfulness judge using Gemini Decisions API (`gemini-decision-1`) or `JUDGE_MODEL`."""

from __future__ import annotations

import logging
from typing import Any, Protocol

from fin_agent.agent.router import parse_json_object
from fin_agent.llm.base import LLMClient

logger = logging.getLogger(__name__)


class FaithfulnessJudge(Protocol):
    """Protocol returning a faithfulness score in [0.0, 1.0]."""

    def score_faithfulness(self, question: str, answer: str, evidence: str) -> float: ...


class FakeJudge:
    """Deterministic offline judge for unit tests (0 network, 0 tokens)."""

    def __init__(self, fixed_score: float = 1.0) -> None:
        self.fixed_score = fixed_score

    def score_faithfulness(self, question: str, answer: str, evidence: str) -> float:
        return self.fixed_score


class GeminiFaithfulnessJudge:
    """Scores answer faithfulness via `gemini-decision-1` (v1beta) or `JUDGE_MODEL`."""

    def __init__(
        self,
        *,
        api_key: str,
        decision_model: str = "gemini-decision-1",
        fallback_llm: LLMClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.decision_model = decision_model
        self.fallback_llm = fallback_llm
        self._decision_client: Any | None = None

    def _get_decision_client(self) -> Any:
        if self._decision_client is None:
            from google import genai

            self._decision_client = genai.Client(
                api_key=self.api_key,
                http_options={"api_version": "v1beta"},
            )
        return self._decision_client

    def score_faithfulness(self, question: str, answer: str, evidence: str) -> float:
        if not answer.strip():
            return 0.0

        shared_input = (
            f"Question:\n{question}\n\n"
            f"Evidence (SQL results and/or 10-K excerpts):\n{evidence or '(none)'}\n\n"
            f"Candidate Answer:\n{answer}"
        )

        # Prefer calibrated Gemini Decisions API (`gemini-decision-1`, 0 output tokens)
        if self.api_key and self.decision_model:
            try:
                client = self._get_decision_client()
                result = client.decisions.create(
                    model=self.decision_model,
                    input=shared_input,
                    questions={
                        "is_faithful": {
                            "type": "noul",
                            "instructions": (
                                "Are all factual claims and numbers in the Candidate Answer "
                                "directly supported by the provided Evidence without fabrication?"
                            ),
                        }
                    },
                )
                ans = result.answers["is_faithful"]
                prob = float(getattr(ans, "noul", 0.0))
                return round(max(0.0, min(1.0, prob)), 4)
            except Exception as exc:
                logger.warning("Decisions API judge failed (%s); falling back to LLM judge", exc)

        if self.fallback_llm is None:
            return 0.0

        prompt = (
            "You are a strict financial faithfulness judge.\n"
            "Given Question, Evidence, and Candidate Answer, decide whether every factual claim "
            "and number in Candidate Answer is supported by Evidence.\n"
            'Return ONLY JSON: {"score": 1.0 or 0.0, "reason": "short explanation"}\n\n'
            f"{shared_input}"
        )
        resp = self.fallback_llm.generate(prompt, temperature=0.0)
        try:
            data = parse_json_object(resp.text)
            return round(max(0.0, min(1.0, float(data.get("score", 0.0)))), 4)
        except Exception:
            return 0.0
