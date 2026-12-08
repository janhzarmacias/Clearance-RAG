"""Fragmentación por sección de Markdown (ver docs/adr/0003)."""

from __future__ import annotations

import re

from .models import Chunk, Document

MAX_CHARS = 900

_HEADING = re.compile(r"^#{1,6}\s+(.*)$")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÑ¿¡\"])")


def split_sentences(text: str) -> list[str]:
    return [s.strip() for line in text.split("\n") for s in _SENTENCE_END.split(line) if s.strip()]


def _sections(body: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in body.split("\n"):
        match = _HEADING.match(line)
        if match:
            sections.append((match.group(1).strip(), []))
        else:
            sections[-1][1].append(line)
    return [(title, "\n".join(lines).strip()) for title, lines in sections if "\n".join(lines).strip()]


def _pack(text: str, max_chars: int) -> list[str]:
    """Agrupa oraciones hasta `max_chars`, repitiendo la última como solape."""
    if len(text) <= max_chars:
        return [text]
    pieces: list[str] = []
    current: list[str] = []
    for sentence in split_sentences(text):
        if current and len(" ".join([*current, sentence])) > max_chars:
            pieces.append(" ".join(current))
            overlap = current[-1]
            current = [overlap] if len(overlap) + len(sentence) < max_chars else []
        current.append(sentence)
    if current:
        pieces.append(" ".join(current))
    return pieces


def chunk_document(doc: Document, body: str, max_chars: int = MAX_CHARS) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section, text in _sections(body):
        for piece in _pack(text, max_chars):
            ordinal = len(chunks) + 1
            chunks.append(Chunk(f"{doc.id}#{ordinal}", doc.id, ordinal, section, piece))
    return chunks


def embedding_text(title: str, section: str, content: str) -> str:
    """Encabezado contextual: un fragmento aislado no dice de qué documento habla."""
    header = f"{title} — {section}" if section else title
    return f"{header}\n{content}"
