"""Orquestación: (caché) → recuperar con permisos → generar → verificar → auditar."""

from __future__ import annotations

import time
from dataclasses import replace

from .cache import AnswerCache
from .config import Settings
from .db import Database
from .embeddings import Embedder, get_embedder
from .guard import apply_guard, remove_links
from .models import Answer, Draft, Principal, RetrievedChunk, Usage
from .providers import Provider, build_provider
from .retrieval import Retriever
from .telemetry import COST, LATENCY, REQUESTS, TOKENS, cost_usd, stage, tracer


class RagService:
    def __init__(
        self,
        db: Database,
        retriever: Retriever,
        provider: Provider,
        cache: AnswerCache | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.db = db
        self.retriever = retriever
        self.provider = provider
        self.cache = cache
        self.settings = settings or Settings()

    @classmethod
    def from_settings(cls, settings: Settings, embedder: Embedder | None = None) -> RagService:
        db = Database(settings.app_database_url, settings.pool_size)
        embedder = embedder or get_embedder(settings.embedding_model)
        retriever = Retriever(db, embedder, settings.top_k, settings.candidate_k, settings.keyword_weight)
        cache = AnswerCache(settings.cache_ttl_seconds) if settings.cache_ttl_seconds > 0 else None
        return cls(db, retriever, build_provider(settings), cache, settings)

    def ask(self, principal: Principal, question: str, channel: str = "api") -> Answer:
        start = time.perf_counter()
        with tracer.start_as_current_span("rag.ask") as span:
            answer = self._answer(principal, question, channel)
            latency = time.perf_counter() - start
            answer = replace(
                answer,
                provider=self.provider.name,
                latency_ms=int(latency * 1000),
                # Un acierto de caché no vuelve a pagar el modelo.
                usage=Usage() if answer.cached else answer.usage,
                cost_usd=0.0 if answer.cached else cost_usd(answer.usage, self.settings),
            )
            with stage("audit"):
                self._audit(principal, question, answer, channel)
            span.set_attributes({
                "rag.channel": channel,
                "rag.provider": self.provider.name,
                "rag.cached": answer.cached,
                "rag.abstained": answer.abstained,
                "rag.context_chunks": len(answer.context),
                "rag.citations": len(answer.citations),
                "gen_ai.request.model": answer.usage.model,
                "gen_ai.usage.input_tokens": answer.usage.input_tokens,
                "gen_ai.usage.output_tokens": answer.usage.output_tokens,
                "rag.cost_usd": answer.cost_usd,
            })
        self._count(answer, channel, latency)
        return answer

    def search(self, principal: Principal, query: str, channel: str, limit: int) -> list[RetrievedChunk]:
        """Fragmentos permitidos, sin generar respuesta (lo usa el servidor MCP). También se audita."""
        start = time.perf_counter()
        chunks = [
            replace(c, content=remove_links(c.content))
            for c in self.retriever.search(principal, query, top_k=limit)
        ]
        answer = Answer(
            answer="", abstained=not chunks, provider="search", context=tuple(chunks),
            latency_ms=int((time.perf_counter() - start) * 1000),
        )
        self._audit(principal, query, answer, channel, action="search")
        self._count(answer, channel, time.perf_counter() - start)
        return chunks

    def list_documents(self, principal: Principal, channel: str) -> list[dict]:
        """Catálogo legible. Los títulos también son información: se audita como cualquier acceso."""
        start = time.perf_counter()
        with self.db.session(principal) as conn:
            documents = conn.execute(
                "SELECT doc_id, title, department, classification FROM documents ORDER BY doc_id"
            ).fetchall()
        answer = Answer(
            answer="", abstained=not documents, provider="list",
            latency_ms=int((time.perf_counter() - start) * 1000),
        )
        self._audit(principal, "", answer, channel, action="list", retrieved=[d["doc_id"] for d in documents])
        return documents

    def _answer(self, principal: Principal, question: str, channel: str) -> Answer:
        key = None
        if self.cache:
            # La versión se lee ANTES de recuperar: si el índice cambia a mitad, la entrada nace caducada.
            key = self.cache.key(principal, question, self.db.index_version(), self.provider.name)
            hit = self.cache.get(key)
            if hit:
                return replace(hit, cached=True)
        with stage("retrieve"):
            context = self.retriever.search(principal, question)
        with stage("generate"):
            try:
                # Sin contexto permitido ni siquiera se llama al modelo.
                draft = self.provider.generate(question, context) if context else Draft(answer="")
            except Exception:
                # Los fragmentos pueden haber salido hacia el modelo: se deja constancia antes de fallar.
                failure = Answer(answer="", abstained=True, provider=self.provider.name, context=tuple(context))
                self._audit(principal, question, failure, channel, failed=True)
                raise
        with stage("guard"):
            answer = replace(apply_guard(draft, context), usage=draft.usage)
        if key:
            self.cache.put(key, answer)
        return answer

    def _audit(
        self,
        principal: Principal,
        question: str,
        answer: Answer,
        channel: str,
        *,
        action: str = "ask",
        retrieved: list[str] | None = None,
        failed: bool = False,
    ) -> None:
        with self.db.session(principal) as conn:
            conn.execute(
                "INSERT INTO audit_log (user_id, roles, channel, question, retrieved, cited, abstained, cached,"
                " provider, latency_ms, input_tokens, output_tokens, cost_usd, action, failed)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    principal.username or principal.subject,
                    list(principal.roles),
                    channel,
                    question,
                    retrieved if retrieved is not None else [c.chunk_id for c in answer.context],
                    [c.chunk_id for c in answer.citations],
                    answer.abstained,
                    answer.cached,
                    answer.provider,
                    answer.latency_ms,
                    answer.usage.input_tokens,
                    answer.usage.output_tokens,
                    answer.cost_usd,
                    action,
                    failed,
                ),
            )

    def _count(self, answer: Answer, channel: str, latency: float) -> None:
        cache = "hit" if answer.cached else "miss"
        outcome = "abstained" if answer.abstained else "answered"
        REQUESTS.labels(channel, answer.provider, outcome, cache).inc()
        LATENCY.labels(channel, cache).observe(latency)
        if answer.usage.model:
            TOKENS.labels(answer.usage.model, "input").inc(answer.usage.input_tokens)
            TOKENS.labels(answer.usage.model, "output").inc(answer.usage.output_tokens)
            COST.labels(answer.usage.model).inc(answer.cost_usd)
