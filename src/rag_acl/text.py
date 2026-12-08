"""Normalización léxica en español, compartida por el modo extractivo y las métricas."""

from __future__ import annotations

import re
import unicodedata

_STOPWORDS = frozenset(
    (
        "a al algo ante como con contra cual cuales cuando cuanta cuantas cuanto cuantos de del desde donde dos el "
        "ella ellas ellos en entre era es esa ese eso esta estan este esto fue ha hace hacen han hasta hay la las le "
        "les lo los mas me mi mis muy no nos o para pero por porque puede pueden puedo que quien quienes se segun ser "
        "si sin sobre son su sus tambien te tiene tienen tengo toda todas todo todos tras tu tus un una unas uno unos "
        "y ya yo"
    ).split()
)
_TOKEN = re.compile(r"\d+(?:[.,]\d+)*|[a-z]+")


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def normalize(text: str) -> str:
    return " ".join(strip_accents(text.lower()).split())


def _stem(token: str) -> str:
    # Recorte deliberadamente simple: une plurales y conjugaciones frecuentes sin dependencias extra.
    return token if token[0].isdigit() else token[:5]


def content_tokens(text: str) -> list[str]:
    return [_stem(t) for t in _TOKEN.findall(normalize(text)) if t not in _STOPWORDS and (len(t) > 1 or t.isdigit())]


def numbers(text: str) -> set[str]:
    return {t for t in _TOKEN.findall(normalize(text)) if t[0].isdigit()}


def coverage(query: str, passage: str) -> float:
    """Fracción de los términos de la pregunta presentes en el pasaje."""
    terms = set(content_tokens(query))
    if not terms:
        return 0.0
    return len(terms & set(content_tokens(passage))) / len(terms)
