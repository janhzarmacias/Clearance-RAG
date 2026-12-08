from dataclasses import replace

import pytest

from rag_acl.config import Settings
from rag_acl.evaluation import Oracle
from rag_acl.models import RetrievedChunk


@pytest.fixture(scope="session")
def settings() -> Settings:
    return replace(Settings(), llm_provider="extractive", auth_mode="demo", cache_ttl_seconds=0, otlp_endpoint="")


@pytest.fixture(scope="session")
def oracle(settings) -> Oracle:
    return Oracle.load(settings.data_dir)


@pytest.fixture(scope="session")
def embedder(settings):
    from rag_acl.embeddings import get_embedder

    return get_embedder(settings.embedding_model)


@pytest.fixture(scope="session")
def indexed(settings, embedder):
    """Base de pruebas creada desde cero e indexada."""
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    from rag_acl.db import init_database
    from rag_acl.ingest import sync

    name = conninfo_to_dict(settings.admin_database_url)["dbname"]
    # Estas pruebas borran datos y desactivan RLS: solo contra una base de pruebas.
    assert name.endswith("_test"), f"la base {name!r} no es de pruebas (debe terminar en _test)"
    server = make_conninfo(settings.admin_database_url, dbname="postgres")
    with psycopg.connect(server, autocommit=True) as conn:
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    init_database(settings.admin_database_url, settings.app_database_url)
    return sync(settings.admin_database_url, settings.data_dir, embedder, settings.embedding_model)


@pytest.fixture(scope="session")
def service(settings, indexed):
    from rag_acl.service import RagService

    instance = RagService.from_settings(settings)
    yield instance
    instance.db.close()


@pytest.fixture
def admin(settings, indexed):
    import psycopg

    with psycopg.connect(settings.admin_database_url, autocommit=True) as conn:
        yield conn


def make_chunk(chunk_id: str = "GEN-001#1", content: str = "El tope es USD 30.", **extra) -> RetrievedChunk:
    values = {
        "chunk_id": chunk_id,
        "doc_id": chunk_id.split("#")[0],
        "title": "Documento",
        "classification": "interno",
        "section": "Sección",
        "content": content,
        "similarity": 0.9,
    }
    return RetrievedChunk(**{**values, **extra})
