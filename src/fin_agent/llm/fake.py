"""Deterministic offline FakeLLM for unit and contract tests (0 network, 0 tokens)."""

from __future__ import annotations

from typing import Any

from fin_agent.llm.base import LLMResponse, Usage


class FakeLLM:
    """Replays a scripted sequence of responses while recording calls and prompts."""

    def __init__(self, responses: list[str], model: str = "fake-llm") -> None:
        if not responses:
            raise ValueError("FakeLLM requires at least one scripted response.")
        self._responses = list(responses)
        self.model = model
        self.calls: int = 0
        self.prompts: list[str] = []
        self.system_instructions: list[str | None] = []

    def generate(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float = 0.0,
        response_mime_type: str | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResponse:
        idx = min(self.calls, len(self._responses) - 1)
        text = self._responses[idx]
        self.calls += 1
        self.prompts.append(prompt)
        self.system_instructions.append(system_instruction)

        in_tok = max(1, len(prompt) // 4)
        out_tok = max(1, len(text) // 4)
        return LLMResponse(
            text=text,
            usage=Usage(
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=in_tok + out_tok,
                latency_ms=0.1,
            ),
            model=self.model,
        )
