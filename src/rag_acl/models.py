"""Tipos compartidos entre las capas."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Principal:
    """Quién pregunta, ya verificado. Es lo único que llega a la capa de datos."""

    subject: str
    roles: tuple[str, ...]
    username: str = ""
    name: str = ""
    issued_at: int = 0


@dataclass(frozen=True)
class User:
    """Persona del directorio ficticio (demo, pruebas y oráculo). La autorización real sale del token."""

    id: str
    name: str
    title: str
    roles: tuple[str, ...]


@dataclass(frozen=True)
class Document:
    id: str
    title: str
    department: str
    classification: str
    allowed_roles: tuple[str, ...]
    body: str
    source_path: str = ""
    # Marcas únicas del contenido restringido. Solo las usan las pruebas; nunca se indexan como metadato.
    canaries: tuple[str, ...] = ()


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    ordinal: int
    section: str
    content: str


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    doc_id: str
    title: str
    classification: str
    section: str
    content: str
    similarity: float = 0.0
    score: float = 0.0


@dataclass(frozen=True)
class Usage:
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class Draft:
    """Respuesta cruda de un proveedor, antes de pasar por la guarda de salida."""

    answer: str
    cited_chunk_ids: tuple[str, ...] = ()
    sufficient: bool = False
    usage: Usage = Usage()


@dataclass(frozen=True)
class Citation:
    ref: int
    chunk_id: str
    doc_id: str
    title: str
    section: str
    classification: str
    snippet: str


@dataclass(frozen=True)
class Answer:
    answer: str
    abstained: bool
    citations: tuple[Citation, ...] = ()
    provider: str = ""
    latency_ms: int = 0
    cached: bool = False
    usage: Usage = Usage()
    cost_usd: float = 0.0
    # Fragmentos que se entregaron al generador (para auditoría y evaluación).
    context: tuple[RetrievedChunk, ...] = field(default=(), compare=False)
