"""Sincronización del índice con la carpeta de documentos.

Cada ejecución deja el índice igual que el origen: añade, actualiza, cambia permisos y **borra**.
Un documento inválido se retira del índice (fail closed) en lugar de conservar la versión anterior.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import psycopg

from .chunking import MAX_CHARS, chunk_document, embedding_text
from .corpus import scan_documents
from .db import vector_literal
from .embeddings import Embedder
from .sanitize import sanitize

log = logging.getLogger(__name__)

MAX_REMOVAL_RATIO = 0.5


class SyncAborted(RuntimeError):
    """La sincronización habría borrado demasiado: probablemente el origen está roto."""


def content_hash(title: str, body: str, model: str) -> str:
    return hashlib.sha256("\x1f".join([model, str(MAX_CHARS), title, body]).encode()).hexdigest()


def sync(admin_url: str, data_dir: Path, embedder: Embedder, model: str, *, force: bool = False) -> dict:
    documents, errors = scan_documents(data_dir)
    for error in errors:
        log.error("documento rechazado: %s", error)

    report: dict = {key: [] for key in ("added", "updated", "permissions_changed", "removed")}
    report.update(unchanged=0, embedded_chunks=0, rejected=errors, sanitized={})

    with psycopg.connect(admin_url) as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('rag-sync'))")  # una sincronización a la vez
        indexed = {
            row[0]: row[1:]
            for row in conn.execute(
                "SELECT doc_id, content_hash, allowed_roles, classification, department, source_path FROM documents"
            )
        }
        removed = sorted(set(indexed) - {d.id for d in documents})
        if indexed and not force and len(removed) / len(indexed) > MAX_REMOVAL_RATIO:
            raise SyncAborted(f"se borrarían {len(removed)} de {len(indexed)} documentos; usa --force si es correcto")
        if removed:
            conn.execute("DELETE FROM documents WHERE doc_id = ANY(%s)", (removed,))  # fragmentos en cascada
            report["removed"] = removed

        for doc in documents:
            body, flags = sanitize(doc.body)
            if flags:
                report["sanitized"][doc.id] = flags
            digest = content_hash(doc.title, body, model)
            metadata = (list(doc.allowed_roles), doc.classification, doc.department, doc.source_path)
            previous = indexed.get(doc.id)

            if previous and previous[0] == digest:
                if previous[1:] == metadata:
                    report["unchanged"] += 1
                else:
                    # Solo cambian permisos o metadatos: un UPDATE, sin recalcular embeddings.
                    conn.execute(
                        "UPDATE documents SET allowed_roles = %s, classification = %s, department = %s,"
                        " source_path = %s WHERE doc_id = %s",
                        (*metadata, doc.id),
                    )
                    report["permissions_changed"].append(doc.id)
                continue

            chunks = chunk_document(doc, body)
            vectors = embedder.embed_passages([embedding_text(doc.title, c.section, c.content) for c in chunks])
            report["embedded_chunks"] += len(chunks)
            conn.execute("DELETE FROM documents WHERE doc_id = %s", (doc.id,))
            conn.execute(
                "INSERT INTO documents (doc_id, title, allowed_roles, classification, department, source_path,"
                " content_hash, flags) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (doc.id, doc.title, *metadata, digest, flags),
            )
            with conn.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO chunks (chunk_id, doc_id, ordinal, title, section, content, embedding)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s::vector)",
                    [
                        (c.chunk_id, doc.id, c.ordinal, doc.title, c.section, c.content, vector_literal(v))
                        for c, v in zip(chunks, vectors, strict=True)
                    ],
                )
            report["updated" if previous else "added"].append(doc.id)

        report["documents"] = conn.execute("SELECT count(*) FROM documents").fetchone()[0]
        report["chunks"] = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
    return report
