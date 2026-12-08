"""Generadores intercambiables. Se elige uno con la variable de entorno LLM_PROVIDER."""

from __future__ import annotations

from ..config import Settings
from .base import Provider, ProviderError
from .extractive import ExtractiveProvider

__all__ = ["Provider", "ProviderError", "build_provider"]


def build_provider(settings: Settings) -> Provider:
    name = settings.llm_provider
    if name == "extractive":
        return ExtractiveProvider(settings.extractive_threshold)
    if name == "anthropic":
        from .anthropic_provider import AnthropicProvider

        return AnthropicProvider(settings.anthropic_model)
    if name in ("openai", "azure_openai"):
        from .openai_provider import OpenAIProvider

        return OpenAIProvider.from_settings(settings)
    raise ValueError(f"LLM_PROVIDER desconocido: {name!r} (usa extractive, anthropic, azure_openai u openai)")
