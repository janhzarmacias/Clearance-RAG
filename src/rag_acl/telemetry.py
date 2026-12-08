"""Trazas (OpenTelemetry), métricas (Prometheus) y coste estimado por consulta.

Regla de privacidad: ni las trazas ni las métricas llevan preguntas, contenido o nombres de usuario.
El detalle por persona vive solo en `audit_log`, que la aplicación no puede leer.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import trace
from prometheus_client import CollectorRegistry, Counter, Histogram

from .config import Settings
from .models import Usage

tracer = trace.get_tracer("rag_acl")

REGISTRY = CollectorRegistry()
REQUESTS = Counter(
    "rag_requests_total", "Consultas atendidas", ["channel", "provider", "outcome", "cache"], registry=REGISTRY
)
LATENCY = Histogram(
    "rag_request_seconds", "Latencia por consulta", ["channel", "cache"], registry=REGISTRY,
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
STAGE = Histogram(
    "rag_stage_seconds", "Latencia por etapa", ["stage"], registry=REGISTRY,
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 10),
)
TOKENS = Counter("rag_tokens_total", "Tokens consumidos", ["model", "direction"], registry=REGISTRY)
COST = Counter("rag_cost_usd_total", "Coste estimado en USD", ["model"], registry=REGISTRY)

# USD por millón de tokens (entrada, salida). Verificar el precio vigente antes de presupuestar.
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}


@contextmanager
def stage(name: str) -> Iterator[None]:
    """Mide una etapa a la vez como traza y como histograma."""
    with tracer.start_as_current_span(f"rag.{name}"), STAGE.labels(name).time():
        yield


def cost_usd(usage: Usage, settings: Settings) -> float:
    if settings.price_input_per_mtok and settings.price_output_per_mtok:
        prices = (float(settings.price_input_per_mtok), float(settings.price_output_per_mtok))
    else:
        prices = PRICES.get(usage.model, (0.0, 0.0))
    return (usage.input_tokens * prices[0] + usage.output_tokens * prices[1]) / 1_000_000


def setup_tracing(settings: Settings, service_name: str) -> None:
    """Sin OTEL_EXPORTER_OTLP_ENDPOINT las trazas no se exportan y su coste es despreciable."""
    if not settings.otlp_endpoint:
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    endpoint = settings.otlp_endpoint.rstrip("/") + "/v1/traces"
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    trace.set_tracer_provider(provider)
