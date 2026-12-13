"""Configuración leída de variables de entorno."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEV_JWT_SECRET = "solo-para-demo-local-cambia-este-secreto"


def _env(name: str, default: str) -> str:
    # Un valor vacío (típico de docker compose con `${VAR:-}`) cuenta como no definido.
    return os.environ.get(name) or default


@dataclass(frozen=True)
class Settings:
    # Dueño del esquema: solo lo usan init-db e ingesta, nunca la API.
    admin_database_url: str = field(
        default_factory=lambda: _env("ADMIN_DATABASE_URL", "postgresql://postgres:postgres@db:5432/rag")
    )
    # Rol sin privilegios sujeto a Row-Level Security: el único que usa la API.
    app_database_url: str = field(
        default_factory=lambda: _env("APP_DATABASE_URL", "postgresql://rag_app:rag_app@db:5432/rag")
    )
    data_dir: Path = field(default_factory=lambda: Path(_env("DATA_DIR", "data")))
    embedding_model: str = field(default_factory=lambda: _env("EMBEDDING_MODEL", "intfloat/multilingual-e5-small"))
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "extractive"))
    # Fragmentos que recibe el generador: un LLM aprovecha 10; el extractivo solo copia uno (docs/adr/0010).
    top_k: int = field(
        default_factory=lambda: int(_env("TOP_K", "5" if _env("LLM_PROVIDER", "extractive") == "extractive" else "10"))
    )
    candidate_k: int = field(default_factory=lambda: int(_env("CANDIDATE_K", "20")))
    # Peso de la búsqueda por palabras clave en la fusión; elegido con conjuntos dev (docs/adr/0004).
    keyword_weight: float = field(default_factory=lambda: float(_env("KEYWORD_WEIGHT", "0.2")))
    pool_size: int = field(default_factory=lambda: int(_env("DB_POOL_SIZE", "8")))

    # Identidad. Por defecto `oidc`: sin configuración explícita, el servicio no arranca en modo demo.
    auth_mode: str = field(default_factory=lambda: _env("AUTH_MODE", "oidc"))
    jwt_secret: str = field(default_factory=lambda: _env("JWT_SECRET", DEV_JWT_SECRET))
    oidc_issuer: str = field(default_factory=lambda: _env("OIDC_ISSUER", ""))
    oidc_jwks_url: str = field(default_factory=lambda: _env("OIDC_JWKS_URL", ""))
    oidc_audience: str = field(default_factory=lambda: _env("OIDC_AUDIENCE", "rag-acl"))
    oidc_web_client_id: str = field(default_factory=lambda: _env("OIDC_WEB_CLIENT_ID", "rag-web"))

    # Segundo emisor, solo en el servidor MCP: tokens delegados de un orquestador de agentes (docs/mcp.md).
    delegation_issuer: str = field(default_factory=lambda: _env("DELEGATION_ISSUER", ""))
    delegation_public_key_file: str = field(default_factory=lambda: _env("DELEGATION_PUBLIC_KEY_FILE", ""))

    # Servidor MCP: audiencia propia, para que un token de la web no sirva aquí ni al revés.
    mcp_audience: str = field(default_factory=lambda: _env("MCP_AUDIENCE", "rag-mcp-server"))
    mcp_resource_url: str = field(default_factory=lambda: _env("MCP_RESOURCE_URL", "http://localhost:8001/mcp"))
    mcp_allowed_hosts: str = field(default_factory=lambda: _env("MCP_ALLOWED_HOSTS", "localhost:*,127.0.0.1:*"))

    # 0 desactiva la caché de respuestas.
    cache_ttl_seconds: int = field(default_factory=lambda: int(_env("CACHE_TTL_SECONDS", "0")))
    # Precio por millón de tokens para estimar el coste. Vacío = tabla interna de telemetry.py.
    price_input_per_mtok: str = field(default_factory=lambda: _env("PRICE_INPUT_PER_MTOK", ""))
    price_output_per_mtok: str = field(default_factory=lambda: _env("PRICE_OUTPUT_PER_MTOK", ""))
    otlp_endpoint: str = field(default_factory=lambda: _env("OTEL_EXPORTER_OTLP_ENDPOINT", ""))

    # Umbral del modo extractivo; se calibra con el conjunto `dev` (ver docs/adr/0005).
    extractive_threshold: float = field(default_factory=lambda: float(_env("EXTRACTIVE_THRESHOLD", "0.62")))

    anthropic_model: str = field(default_factory=lambda: _env("ANTHROPIC_MODEL", "claude-opus-5-5"))
    openai_base_url: str = field(default_factory=lambda: _env("OPENAI_BASE_URL", ""))
    openai_api_key: str = field(default_factory=lambda: _env("OPENAI_API_KEY", ""))
    openai_model: str = field(default_factory=lambda: _env("OPENAI_MODEL", ""))
    azure_openai_endpoint: str = field(default_factory=lambda: _env("AZURE_OPENAI_ENDPOINT", ""))
    azure_openai_api_key: str = field(default_factory=lambda: _env("AZURE_OPENAI_API_KEY", ""))
    azure_openai_deployment: str = field(default_factory=lambda: _env("AZURE_OPENAI_DEPLOYMENT", ""))
