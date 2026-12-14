"""LLM client protocol and response/usage models."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, Field


class Usage(BaseModel):
    """Token and latency telemetry for a single LLM call."""

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    latency_ms: float = 0.0


class LLMResponse(BaseModel):
    """Structured return value from an LLMClient.generate call."""

    text: str
    usage: Usage = Field(default_factory=Usage)
    model: str = ""


class LLMClient(Protocol):
    """Protocol implemented by GeminiClient and FakeLLM."""

    model: str

    def generate(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float = 0.0,
        response_mime_type: str | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResponse: ...
