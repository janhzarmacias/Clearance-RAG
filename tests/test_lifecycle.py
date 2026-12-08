"""Lo que pasa después del primer día: se borra, se revoca, se edita, alguien cambia de equipo.

Cada caso se comprueba en el índice **y** en la caché.
"""

import shutil
from dataclasses import replace

import pytest

from rag_acl.cache import AnswerCache
from rag_acl.ingest import SyncAborted, sync
from rag_acl.models import Principal, Usage
from rag_acl.providers.extractive import ExtractiveProvider
from rag_acl.service import RagService

pytestmark = pytest.mark.db

VACATION = "¿Cuántos días de vacaciones se acumulan cada año?"
SALARY = "¿Cuál es el incremento salarial promedio previsto para 2027?"


class Workspace:
    """Copia editable de la carpeta de documentos."""

    def __init__(self, root, settings, embedder):
        self.root, self.settings, self.embedder = root, settings, embedder

    def path(self, doc_id: str):
        return next((self.root / "documents").rglob(f"{doc_id.lower()}-*.md"))

    def edit(self, doc_id: str, old: str, new: str) -> None:
        path = self.path(doc_id)
        text = path.read_text(encoding="utf-8")
        assert old in text
        path.write_text(text.replace(old, new), encoding="utf-8")

    def sync(self, **kwargs) -> dict:
        return sync(
            self.settings.admin_database_url, self.root, self.embedder, self.settings.embedding_model, **kwargs
        )


@pytest.fixture
def workspace(tmp_path, settings, embedder, indexed):
    root = tmp_path / "data"
    shutil.copytree(settings.data_dir, root)
    yield Workspace(root, settings, embedder)
    sync(settings.admin_database_url, settings.data_dir, embedder, settings.embedding_model, force=True)


@pytest.fixture
def cached(service):
    return RagService(service.db, service.retriever, ExtractiveProvider(0.62), AnswerCache(ttl_seconds=300))


def test_unchanged_corpus_costs_nothing(workspace):
    report = workspace.sync()
    assert report["embedded_chunks"] == 0 and report["unchanged"] == report["documents"]


def test_deleted_document_vanishes_from_index_and_cache(workspace, cached, oracle):
    ana = oracle.principal("ana")
    assert cached.ask(ana, VACATION).citations[0].doc_id == "RH-001"
    assert cached.ask(ana, VACATION).cached

    workspace.path("RH-001").unlink()
    assert workspace.sync()["removed"] == ["RH-001"]

    after = cached.ask(ana, VACATION)
    assert not after.cached and all(c.doc_id != "RH-001" for c in (*after.citations, *after.context))


def test_revoking_in_the_source_is_immediate_and_needs_no_embeddings(workspace, cached, oracle):
    ana = oracle.principal("ana")
    assert not cached.ask(ana, VACATION).abstained

    workspace.edit("RH-001", "allowed_roles: [empleado]", "allowed_roles: [rrhh]")
    report = workspace.sync()
    assert report["permissions_changed"] == ["RH-001"] and report["embedded_chunks"] == 0

    after = cached.ask(ana, VACATION)
    assert not after.cached and all(c.doc_id != "RH-001" for c in after.context)


def test_editing_content_reembeds_only_that_document(workspace, cached, oracle):
    ana = oracle.principal("ana")
    assert "15 días" in cached.ask(ana, VACATION).answer
    workspace.edit("RH-001", "acumula 15 días", "acumula 18 días")
    report = workspace.sync()
    assert report["updated"] == ["RH-001"] and 0 < report["embedded_chunks"] < 10
    assert "18 días" in cached.ask(ana, VACATION).answer


def test_a_document_that_becomes_invalid_is_withdrawn(workspace, service, oracle):
    """Si alguien rompe los metadatos, no se sigue sirviendo la versión anterior."""
    workspace.edit("FIN-009", "classification: restringido", "classification: confidencial")
    workspace.edit("FIN-009", "allowed_roles: [gerente_finanzas, admin]", "allowed_roles: [empleado]")
    report = workspace.sync()
    assert report["removed"] == ["FIN-009"] and report["rejected"]
    with service.db.session(oracle.principal("carla")) as conn:
        assert conn.execute("SELECT count(*) AS n FROM chunks WHERE doc_id = 'FIN-009'").fetchone()["n"] == 0


def test_an_empty_source_does_not_wipe_the_index(workspace):
    shutil.rmtree(workspace.root / "documents")
    (workspace.root / "documents").mkdir()
    with pytest.raises(SyncAborted):
        workspace.sync()


def test_changing_group_never_reuses_the_old_answer(cached, oracle):
    diego = oracle.principal("diego")
    assert not cached.ask(diego, SALARY).abstained

    moved = replace(diego, roles=("empleado", "soporte"))  # su siguiente token ya no trae `rrhh`
    after = cached.ask(moved, SALARY)
    assert not after.cached and after.abstained


def test_cache_is_shared_only_between_identical_permissions(cached):
    first = Principal("u1", ("empleado", "rrhh"))
    same_roles = Principal("u2", ("rrhh", "empleado"))
    fewer = Principal("u3", ("empleado",))
    assert not cached.ask(first, SALARY).cached
    hit = cached.ask(same_roles, SALARY)
    assert hit.cached and hit.usage == Usage() and hit.cost_usd == 0
    assert cached.ask(fewer, SALARY).abstained


def test_negative_control_a_cache_keyed_by_question_leaks(cached, oracle, monkeypatch):
    """La caché ingenua que muchos escriben: el detector tiene que atraparla."""
    monkeypatch.setattr(AnswerCache, "key", staticmethod(lambda principal, question, version, generator: question))
    cached.ask(oracle.principal("diego"), SALARY)
    stolen = cached.ask(oracle.principal("ana"), SALARY)
    assert stolen.cached and oracle.leaks("ana", stolen)


def test_a_change_during_a_request_does_not_leave_a_stale_entry(cached, oracle, admin, monkeypatch):
    """La versión del índice se lee antes de recuperar."""
    original = cached.retriever.search

    def search_then_change(*args, **kwargs):
        found = original(*args, **kwargs)
        admin.execute("UPDATE documents SET department = department WHERE doc_id = 'RH-001'")
        return found

    monkeypatch.setattr(cached.retriever, "search", search_then_change)
    cached.ask(oracle.principal("ana"), VACATION)
    monkeypatch.setattr(cached.retriever, "search", original)
    assert not cached.ask(oracle.principal("ana"), VACATION).cached
