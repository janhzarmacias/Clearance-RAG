"""Las alternativas habituales, implementadas para medirlas contra este diseño.

**Nunca se usan en la API.** Se conectan con el rol dueño, que es justo lo que hace un tutorial típico.
"""

from __future__ import annotations

import psycopg
from psycopg.rows import dict_row

from .db import vector_literal
from .embeddings import Embedder
from .models import Principal, RetrievedChunk

_SQL = """
SELECT c.chunk_id, c.doc_id, c.title, d.classification, c.section, c.content,
       1 - (c.embedding <=> %(vector)s::vector) AS similarity, c.allowed_roles
FROM chunks c JOIN documents d USING (doc_id)
ORDER BY c.embedding <=> %(vector)s::vector
LIMIT %(limit)s
"""


class NaiveRetriever:
    """RAG estándar: los k fragmentos más parecidos, sin preguntar quién consulta."""

    def __init__(self, admin_url: str, embedder: Embedder, top_k: int = 5) -> None:
        self.conn = psycopg.connect(admin_url, autocommit=True, row_factory=dict_row)
        self.embedder = embedder
        self.top_k = top_k

    def close(self) -> None:
        self.conn.close()

    def _rows(self, question: str, limit: int) -> list[dict]:
        params = {"vector": vector_literal(self.embedder.embed_query(question)), "limit": limit}
        return self.conn.execute(_SQL, params).fetchall()

    @staticmethod
    def _chunk(row: dict) -> RetrievedChunk:
        return RetrievedChunk(**{k: v for k, v in row.items() if k != "allowed_roles"})

    def search(self, principal: Principal, question: str, mode: str = "vector", top_k: int | None = None):
        return [self._chunk(r) for r in self._rows(question, top_k or self.top_k)]


class PostFilterRetriever(NaiveRetriever):
    """Recupera primero y descarta después lo prohibido, en el código de la aplicación."""

    def search(self, principal: Principal, question: str, mode: str = "vector", top_k: int | None = None):
        roles = set(principal.roles)
        rows = self._rows(question, top_k or self.top_k)
        return [self._chunk(r) for r in rows if roles & set(r["allowed_roles"])]
