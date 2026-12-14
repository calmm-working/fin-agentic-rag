"""Gemini LLM client built on `google-genai` >= 3.5 Interactions API."""

from __future__ import annotations

import logging
import os
import time
from typing import Any

from fin_agent.config import get_settings
from fin_agent.llm.base import LLMResponse, Usage

logger = logging.getLogger(__name__)

_DEPRECATED_MODEL_PREFIXES: tuple[str, ...] = (
    "gemini-2.5-",
    "gemini-2.0-",
    "gemini-1.5-",
    "gemini-1.0-",
)


def _validate_model_name(model: str) -> str:
    cleaned = model.strip()
    if not cleaned:
        raise ValueError("Gemini model name must not be empty.")
    low = cleaned.lower()
    for prefix in _DEPRECATED_MODEL_PREFIXES:
        if low.startswith(prefix):
            raise ValueError(
                f"Deprecated Gemini model '{model}' is forbidden. "
                "Use current models from config/env (e.g. gemini-4-hydrogen)."
            )
    return cleaned


class GeminiClient:
    """Wrapper around `google.genai.Client.interactions.create` with token/latency telemetry."""

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        store: bool = False,
    ) -> None:
        self.model = _validate_model_name(model)
        self._api_key = api_key
        self.store = store
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            key = self._api_key or get_settings().gemini_api_key or os.environ.get("GEMINI_API_KEY")
            if not key:
                raise ValueError(
                    "Missing GEMINI_API_KEY. Set it in .env or pass api_key to GeminiClient."
                )
            self._client = genai.Client(api_key=key)
        return self._client

    def generate(
        self,
        prompt: str,
        *,
        system_instruction: str | None = None,
        temperature: float = 0.0,
        response_mime_type: str | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResponse:
        client = self._get_client()

        kwargs: dict[str, Any] = {
            "model": self.model,
            "input": prompt,
            "store": self.store,
            "generation_config": {"temperature": temperature},
        }
        if system_instruction:
            kwargs["system_instruction"] = system_instruction
        if response_mime_type:
            kwargs["response_mime_type"] = response_mime_type
        if response_schema is not None:
            kwargs["response_format"] = response_schema

        t0 = time.perf_counter()
        interaction = client.interactions.create(**kwargs)
        latency_ms = (time.perf_counter() - t0) * 1000.0

        text = getattr(interaction, "output_text", None) or ""
        raw_usage = getattr(interaction, "usage", None)

        input_tokens = int(getattr(raw_usage, "total_input_tokens", None) or 0)
        output_tokens = int(getattr(raw_usage, "total_output_tokens", None) or 0)
        total_tokens = int(
            getattr(raw_usage, "total_tokens", None) or (input_tokens + output_tokens)
        )

        logger.debug(
            "Gemini call model=%s latency=%.1fms in=%d out=%d",
            self.model,
            latency_ms,
            input_tokens,
            output_tokens,
        )
        return LLMResponse(
            text=text,
            usage=Usage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                latency_ms=round(latency_ms, 2),
            ),
            model=self.model,
        )
