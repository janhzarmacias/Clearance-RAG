"""Claude a través del SDK oficial, con salida estructurada."""

from __future__ import annotations

import os
from dataclasses import replace

import anthropic

from ..models import Draft, RetrievedChunk, Usage
from .base import ANSWER_SCHEMA, SYSTEM_PROMPT, ProviderError, build_user_prompt, parse_draft

# Modelos que admiten reintento del lado del servidor cuando un clasificador rechaza la petición.
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2"}


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str, client: anthropic.Anthropic | None = None) -> None:
        self.model = model
        # Sin argumentos, el SDK toma ANTHROPIC_API_KEY o el perfil de `ant auth login`.
        self.client = client or anthropic.Anthropic()
        # Respuesta fundamentada y corta: poco esfuerzo basta. Cambiarlo solo midiendo.
        self.effort = os.environ.get("ANTHROPIC_EFFORT") or "low"

    def generate(self, question: str, context: list[RetrievedChunk]) -> Draft:
        output_config: dict = {"format": {"type": "json_schema", "schema": ANSWER_SCHEMA}}
        extra: dict = {}
        if self.model in _FALLBACK_MODELS:
            output_config["effort"] = self.effort
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": build_user_prompt(question, context)}],
                output_config=output_config,
                **extra,
            )
        except anthropic.APIError as exc:
            raise ProviderError(f"Claude API: {type(exc).__name__}") from exc

        usage = Usage(response.model, response.usage.input_tokens, response.usage.output_tokens)
        # Un rechazo o una salida cortada no son una respuesta (pero sí se pagan).
        if response.stop_reason in ("refusal", "max_tokens"):
            return Draft(answer="", usage=usage)
        text = next((block.text for block in response.content if block.type == "text"), "")
        return replace(parse_draft(text), usage=usage)
