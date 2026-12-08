"""Guarda de salida: lo que devuelve el modelo se trata como entrada no confiable."""

from __future__ import annotations

import re

from .models import Answer, Citation, Draft, RetrievedChunk

# Mismo texto exista o no el documento: decir "no tienes permiso" revelaría que existe.
ABSTENTION = "No encontré información suficiente para responder con los documentos a los que tienes acceso."

_MD_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"(?i)\b(?:https?|ftp|file|data|javascript):[^\s)>\]\"']+|\bwww\.[^\s)>\]\"']+")
_INLINE_REF = re.compile(r"\[\s*[A-Z]{2,5}-\d{3}#\d+\s*\]")


def remove_links(text: str) -> str:
    """Un enlace o imagen en la respuesta es el canal típico de exfiltración tras una inyección."""
    text = _MD_LINK.sub(r"\1", text)
    return _URL.sub("[enlace eliminado]", text)


def apply_guard(draft: Draft, context: list[RetrievedChunk]) -> Answer:
    allowed = {c.chunk_id: c for c in context}
    cited = [cid for cid in dict.fromkeys(draft.cited_chunk_ids) if cid in allowed]
    text = remove_links(_INLINE_REF.sub("", draft.answer)).strip()

    # Sin una cita verificable contra el contexto entregado, no hay respuesta.
    if not draft.sufficient or not cited or not text:
        return Answer(answer=ABSTENTION, abstained=True, context=tuple(context))

    citations = tuple(
        Citation(
            ref=position,
            chunk_id=cid,
            doc_id=allowed[cid].doc_id,
            title=allowed[cid].title,
            section=allowed[cid].section,
            classification=allowed[cid].classification,
            snippet=allowed[cid].content[:300],
        )
        for position, cid in enumerate(cited, start=1)
    )
    return Answer(answer=text, abstained=False, citations=citations, context=tuple(context))
