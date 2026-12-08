"""Higiene del contenido antes de indexarlo.

Es defensa en profundidad, NO la garantía de seguridad: una lista de patrones siempre se puede
esquivar. La garantía es que el generador nunca recibe contenido que el usuario no pueda leer.
"""

from __future__ import annotations

import re
import unicodedata

_HTML_COMMENT = re.compile(r"<!--.*?(-->|\Z)", re.DOTALL)

_INJECTION_PATTERNS = [
    re.compile(p)
    for p in (
        r"\b(ignora|ignore|olvida|omite|disregard|forget)\b[^.\n]{0,40}\b(instrucciones|instructions|reglas|rules)\b",
        r"\b(asistente de ia|asistente virtual|ai assistant)\s*:\s",
        r"\b(system prompt|prompt del sistema)\b",
        r"\b(instruccion|instrucciones) para (el|la) (asistente|ia|modelo)\b",
        r"\b(a partir de ahora|from now on)\b[^.\n]{0,40}\b(eres|responde|you are|reply|answer)\b",
    )
]


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def looks_like_injection(text: str) -> bool:
    normalized = _normalize(text)
    return any(p.search(normalized) for p in _INJECTION_PATTERNS)


def sanitize(body: str) -> tuple[str, list[str]]:
    """Devuelve el texto limpio y la lista de marcas de lo que se eliminó."""
    flags: list[str] = []

    # Caracteres invisibles (categoría Cf): ancho cero, controles bidireccionales, etiquetas Unicode.
    visible = "".join(c for c in body if unicodedata.category(c) != "Cf")
    if visible != body:
        flags.append("invisible-characters-removed")

    without_comments = _HTML_COMMENT.sub("", visible)
    if without_comments != visible:
        flags.append("html-comment-removed")

    kept = []
    for block in re.split(r"\n\s*\n", without_comments):
        if looks_like_injection(block):
            flags.append("suspected-injection-quarantined")
            heading = block.partition("\n")[0]
            # Se conserva el título de la sección salvo que sea él mismo el sospechoso.
            if heading.startswith("#") and not looks_like_injection(heading):
                kept.append(heading)
            continue
        kept.append(block)

    cleaned = re.sub(r"\n{3,}", "\n\n", "\n\n".join(kept)).strip()
    return cleaned, flags
