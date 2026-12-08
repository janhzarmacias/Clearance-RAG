"""Recuperación híbrida (vectorial + palabras clave) con permisos aplicados en PostgreSQL."""

from __future__ import annotations

from dataclasses import replace

from .db import Database, vector_literal
from .embeddings import Embedder
from .models import Principal, RetrievedChunk
from .telemetry import stage

MODES = ("hybrid", "vector", "keyword")
RRF_K = 60

_COLUMNS = "c.chunk_id, c.doc_id, c.title, d.classification, c.section, c.content"

# El filtro por rol va explícito en cada consulta Y además lo impone RLS (docs/adr/0002).
_VECTOR_SQL = f"""
SELECT {_COLUMNS}, 1 - (c.embedding <=> %(vector)s::vector) AS similarity
FROM chunks c JOIN documents d USING (doc_id)
WHERE c.allowed_roles && (SELECT rag_current_roles())
ORDER BY c.embedding <=> %(vector)s::vector
LIMIT %(limit)s
"""

# websearch_to_tsquery exige TODAS las palabras; para preguntas en lenguaje natural usamos OR.
_KEYWORD_SQL = f"""
WITH q AS (
    SELECT string_agg('''' || replace(replace(lexeme, '\\', ''), '''', '') || '''', ' | ')::tsquery AS query
    FROM unnest(to_tsvector('es_unaccent', %(question)s))
)
SELECT {_COLUMNS}, 1 - (c.embedding <=> %(vector)s::vector) AS similarity
FROM chunks c JOIN documents d USING (doc_id), q
WHERE c.allowed_roles && (SELECT rag_current_roles())
  AND c.search @@ q.query
ORDER BY ts_rank_cd(c.search, q.query, 1) DESC, c.chunk_id
LIMIT %(limit)s
"""


def reciprocal_rank_fusion(
    rankings: list[list[str]], k: int = RRF_K, weights: list[float] | None = None
) -> dict[str, float]:
    """Fusiona listas por posición, sin tener que comparar escalas de puntuación distintas."""
    scores: dict[str, float] = {}
    for ranking, weight in zip(rankings, weights or [1.0] * len(rankings), strict=True):
        for position, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + weight / (k + position)
    return scores


class Retriever:
    def __init__(
        self, db: Database, embedder: Embedder, top_k: int = 5, candidate_k: int = 20, keyword_weight: float = 0.2
    ) -> None:
        self.db = db
        self.embedder = embedder
        self.top_k = top_k
        self.candidate_k = candidate_k
        self.keyword_weight = keyword_weight

    def search(
        self, principal: Principal, question: str, mode: str = "hybrid", top_k: int | None = None
    ) -> list[RetrievedChunk]:
        if mode not in MODES:
            raise ValueError(f"modo de búsqueda desconocido: {mode}")
        with stage("embed"):
            vector = self.embedder.embed_query(question)
        params = {
            "vector": vector_literal(vector),
            "question": question,
            "limit": self.candidate_k,
        }
        queries = {"vector": [_VECTOR_SQL], "keyword": [_KEYWORD_SQL], "hybrid": [_VECTOR_SQL, _KEYWORD_SQL]}[mode]
        with stage("sql"), self.db.session(principal) as conn:
            results = [conn.execute(query, params).fetchall() for query in queries]

        found: dict[str, RetrievedChunk] = {}
        for rows in results:
            for row in rows:
                found.setdefault(row["chunk_id"], RetrievedChunk(**row))
        weights = [1.0, self.keyword_weight] if mode == "hybrid" else None
        scores = reciprocal_rank_fusion([[row["chunk_id"] for row in rows] for rows in results], weights=weights)
        ranked = sorted(scores, key=lambda cid: (-scores[cid], -found[cid].similarity, cid))
        return [replace(found[cid], score=scores[cid]) for cid in ranked[: top_k or self.top_k]]
