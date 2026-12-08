"""Azure OpenAI / Microsoft Foundry (API v1) y cualquier endpoint compatible con OpenAI."""

from __future__ import annotations

from dataclasses import replace

import openai

from ..config import Settings
from ..models import Draft, RetrievedChunk, Usage
from .base import ANSWER_SCHEMA, SYSTEM_PROMPT, ProviderError, build_user_prompt, parse_draft


class OpenAIProvider:
    def __init__(self, model: str, client: openai.OpenAI, name: str = "openai") -> None:
        self.model = model
        self.client = client
        self.name = name

    @classmethod
    def from_settings(cls, settings: Settings) -> OpenAIProvider:
        if settings.llm_provider == "azure_openai":
            required = {
                "AZURE_OPENAI_ENDPOINT": settings.azure_openai_endpoint,
                "AZURE_OPENAI_API_KEY": settings.azure_openai_api_key,
                "AZURE_OPENAI_DEPLOYMENT": settings.azure_openai_deployment,
            }
            base_url = settings.azure_openai_endpoint.rstrip("/") + "/openai/v1/"
            key, model = settings.azure_openai_api_key, settings.azure_openai_deployment
        else:
            required = {"OPENAI_API_KEY": settings.openai_api_key, "OPENAI_MODEL": settings.openai_model}
            base_url = settings.openai_base_url or None
            key, model = settings.openai_api_key, settings.openai_model
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise ValueError(f"faltan variables de entorno: {', '.join(missing)}")
        return cls(model, openai.OpenAI(base_url=base_url, api_key=key), settings.llm_provider)

    def generate(self, question: str, context: list[RetrievedChunk]) -> Draft:
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": build_user_prompt(question, context)},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "grounded_answer", "strict": True, "schema": ANSWER_SCHEMA},
                },
            )
        except openai.APIError as exc:
            raise ProviderError(f"API compatible con OpenAI: {type(exc).__name__}") from exc

        reported = response.usage
        usage = Usage(
            self.model,
            reported.prompt_tokens if reported else 0,
            reported.completion_tokens if reported else 0,
        )
        choice = response.choices[0]
        if choice.finish_reason in ("content_filter", "length") or not choice.message.content:
            return Draft(answer="", usage=usage)
        return replace(parse_draft(choice.message.content), usage=usage)
