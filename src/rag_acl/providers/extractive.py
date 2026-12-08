"""Generador sin LLM: devuelve el fragmento más pertinente, o se abstiene.

Sirve para correr el proyecto gratis y para que CI sea determinista. No redacta ni razona:
es la línea base contra la que comparar un LLM.
"""

from __future__ import annotations

from ..chunking import split_sentences
from ..models import Draft, RetrievedChunk
from ..text import coverage

ALPHA = 0.5
MAX_ANSWER_CHARS = 450


def relevance(question: str, chunk: RetrievedChunk, alpha: float = ALPHA) -> float:
    """Mezcla de similitud semántica y cobertura de los términos de la pregunta."""
    lexical = coverage(question, f"{chunk.title} {chunk.section} {chunk.content}")
    return alpha * chunk.similarity + (1 - alpha) * lexical


class ExtractiveProvider:
    name = "extractive"

    def __init__(self, threshold: float) -> None:
        self.threshold = threshold

    def generate(self, question: str, context: list[RetrievedChunk]) -> Draft:
        if not context:
            return Draft(answer="")
        best = max(context, key=lambda c: relevance(question, c))
        if relevance(question, best) < self.threshold:
            return Draft(answer="")
        answer = best.content.replace("\n", " ")
        if len(answer) > MAX_ANSWER_CHARS:
            sentences = split_sentences(best.content)
            top = sorted(sentences, key=lambda s: -coverage(question, s))[:3]
            answer = " ".join(s for s in sentences if s in top)
        return Draft(answer=answer, cited_chunk_ids=(best.chunk_id,), sufficient=True)
