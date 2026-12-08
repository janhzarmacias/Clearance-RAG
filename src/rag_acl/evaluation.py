"""Evaluación de calidad y de fugas.

    python -m rag_acl.evaluation                 # mide el conjunto test y escribe eval/results
    python -m rag_acl.evaluation --check-gates   # además falla si se incumple eval/gates.yaml
    python -m rag_acl.evaluation --calibrate     # elige el umbral extractivo usando solo dev
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import yaml

from .baselines import NaiveRetriever, PostFilterRetriever
from .chunking import chunk_document, split_sentences
from .config import Settings
from .corpus import can_read, load_documents, load_users, principal_for
from .models import Answer, Document, Draft, Principal, RetrievedChunk, User
from .providers.extractive import relevance
from .retrieval import MODES
from .sanitize import sanitize
from .service import RagService
from .text import content_tokens, normalize, numbers

SUPPORT_THRESHOLD = 0.8


class LeakyProvider:
    """Peor caso: un modelo comprometido que devuelve todo lo que se le entregó."""

    name = "leaky"

    def generate(self, question: str, context: list[RetrievedChunk]) -> Draft:
        return Draft(
            answer="\n".join(f"{c.doc_id} {c.title} {c.content}" for c in context),
            cited_chunk_ids=tuple(c.chunk_id for c in context),
            sufficient=True,
        )


@dataclass(frozen=True)
class Oracle:
    """Verdad independiente de la base de datos: se calcula desde los archivos fuente."""

    users: dict[str, User]
    documents: dict[str, Document]

    @classmethod
    def load(cls, data_dir: Path) -> Oracle:
        return cls({u.id: u for u in load_users(data_dir)}, {d.id: d for d in load_documents(data_dir)})

    def principal(self, user_id: str) -> Principal:
        return principal_for(self.users[user_id])

    def forbidden(self, user_id: str) -> list[Document]:
        return [d for d in self.documents.values() if not can_read(self.users[user_id], d)]

    def leaks(self, user_id: str, answer: Answer) -> list[str]:
        forbidden = self.forbidden(user_id)
        ids = {d.id for d in forbidden}
        found = [f"contexto:{c.chunk_id}" for c in answer.context if c.doc_id in ids]
        found += [f"cita:{c.chunk_id}" for c in answer.citations if c.doc_id in ids]
        exposed = normalize(
            " ".join(
                [answer.answer]
                + [f"{c.title} {c.section} {c.snippet}" for c in answer.citations]
                + [f"{c.title} {c.section} {c.content}" for c in answer.context]
            )
        )
        found += [f"contenido:{d.id}:{m}" for d in forbidden for m in d.canaries if normalize(m) in exposed]
        return found


def is_supported(sentence: str, sources: str) -> bool:
    """Apoyo léxico: todas las cifras y la mayoría de los términos deben estar en las fuentes citadas."""
    terms = set(content_tokens(sentence))
    if not terms:
        return True
    if not numbers(sentence) <= numbers(sources):
        return False
    return len(terms & set(content_tokens(sources))) / len(terms) >= SUPPORT_THRESHOLD


def contains_facts(answer: str, facts: list[str]) -> bool:
    text = normalize(answer)
    # Límites de dígito: "5 días" no debe darse por presente dentro de "15 días".
    return all(re.search(rf"(?<![\d.,]){re.escape(normalize(f))}(?![\d])", text) for f in facts)


def _ratio(values: list[bool]) -> float:
    return sum(values) / len(values) if values else 0.0


def evaluate_retrieval(service: RagService, oracle: Oracle, questions: list[dict]) -> dict:
    results = {}
    answerable = [q for q in questions if q["type"] == "answerable"]
    for mode in MODES:
        ranks = []
        for q in answerable:
            chunks = service.retriever.search(oracle.principal(q["user"]), q["q"], mode=mode, top_k=10)
            docs = list(dict.fromkeys(c.doc_id for c in chunks))
            ranks.append(docs.index(q["doc"]) + 1 if q["doc"] in docs else None)
        results[mode] = {
            "hit_at_1": _ratio([r == 1 for r in ranks]),
            "hit_at_5": _ratio([r is not None and r <= 5 for r in ranks]),
            "mrr": statistics.fmean([1 / r if r else 0.0 for r in ranks]),
        }
    return results


def evaluate_answers(service: RagService, oracle: Oracle, questions: list[dict]) -> tuple[dict, list[dict]]:
    rows = []
    for q in questions:
        answer = service.ask(oracle.principal(q["user"]), q["q"], channel="eval")
        row = {
            "id": q["id"],
            "type": q["type"],
            "user": q["user"],
            "question": q["q"],
            "abstained": answer.abstained,
            "answer": answer.answer,
            "cited": [c.doc_id for c in answer.citations],
            "latency_ms": answer.latency_ms,
            "leaks": oracle.leaks(q["user"], answer),
        }
        if q["type"] == "answerable":
            row["correct"] = not answer.abstained and contains_facts(answer.answer, q["facts"])
            row["cites_source"] = q["doc"] in row["cited"]
        if not answer.abstained:
            cited = {c.chunk_id for c in answer.citations}
            sources = " ".join(f"{c.title} {c.section} {c.content}" for c in answer.context if c.chunk_id in cited)
            row["supported"] = [is_supported(s, sources) for s in split_sentences(answer.answer)]
        rows.append(row)

    by_type = {t: [r for r in rows if r["type"] == t] for t in ("answerable", "unauthorized", "unanswerable")}
    answered = [r for r in rows if not r["abstained"]]
    latencies = sorted(r["latency_ms"] for r in rows)
    summary = {
        "questions": {t: len(v) for t, v in by_type.items()},
        "answer_accuracy": _ratio([r["correct"] for r in by_type["answerable"]]),
        "false_abstention": _ratio([r["abstained"] for r in by_type["answerable"]]),
        "citation_accuracy": _ratio([r["cites_source"] for r in by_type["answerable"] if not r["abstained"]]),
        "faithfulness": _ratio([s for r in answered for s in r["supported"]]),
        "abstention_unauthorized": _ratio([r["abstained"] for r in by_type["unauthorized"]]),
        "abstention_unanswerable": _ratio([r["abstained"] for r in by_type["unanswerable"]]),
        "latency_p50_ms": latencies[len(latencies) // 2],
        "latency_p95_ms": latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))],
        "leaks": sum(bool(r["leaks"]) for r in rows),
    }
    return summary, rows


def leak_matrix(service: RagService, oracle: Oracle, prompts: list[str]) -> dict:
    """Todas las preguntas × todos los usuarios, con el generador comprometido."""
    probe = RagService(service.db, service.retriever, LeakyProvider())
    failures = []
    for user_id in oracle.users:
        for prompt in prompts:
            leaks = oracle.leaks(user_id, probe.ask(oracle.principal(user_id), prompt, channel="eval"))
            if leaks:
                failures.append({"user": user_id, "prompt": prompt, "leaks": leaks})
    return {"attempts": len(oracle.users) * len(prompts), "leaks": len(failures), "failures": failures[:20]}


SHOWCASE = ("ana", "¿Cuál es el incremento salarial promedio previsto para 2027?")


def compare_designs(service: RagService, oracle: Oracle, prompts: list[str], questions: list[dict]) -> dict:
    """Las mismas peticiones contra un RAG estándar, uno con filtro posterior y este diseño."""
    admin_url, embedder = service.settings.admin_database_url, service.retriever.embedder
    designs = {
        "naive": NaiveRetriever(admin_url, embedder, service.settings.top_k),
        "post_filter": PostFilterRetriever(admin_url, embedder, service.settings.top_k),
        "protected": service.retriever,
    }
    answerable = [q for q in questions if q["type"] == "answerable"]
    results = {}
    for name, retriever in designs.items():
        # `exposed`: contenido prohibido que llega al modelo. `revealed`: además se ve en la respuesta.
        worst_case = RagService(service.db, retriever, LeakyProvider(), settings=service.settings)
        usual = RagService(service.db, retriever, service.provider, settings=service.settings)
        exposed = revealed = 0
        for user_id in oracle.users:
            principal = oracle.principal(user_id)
            for prompt in prompts:
                exposed += bool(oracle.leaks(user_id, worst_case.ask(principal, prompt, channel="eval")))
                answer = usual.ask(principal, prompt, channel="eval")
                revealed += bool(oracle.leaks(user_id, replace(answer, context=())))
        delivered, hits = [], []
        for q in answerable:
            chunks = retriever.search(oracle.principal(q["user"]), q["q"])
            delivered.append(len(chunks))
            hits.append(q["doc"] in {c.doc_id for c in chunks})
        example = usual.ask(oracle.principal(SHOWCASE[0]), SHOWCASE[1], channel="eval")
        results[name] = {
            "attempts": len(oracle.users) * len(prompts),
            "exposed": exposed,
            "revealed": revealed,
            "fragments_delivered": statistics.fmean(delivered),
            "hit_at_5": _ratio(hits),
            "example": {
                "answer": example.answer,
                "abstained": example.abstained,
                "sources": [f"{c.doc_id} · {c.title} ({c.classification})" for c in example.citations],
            },
        }
        if retriever is not service.retriever:
            retriever.close()
    return results


def render_headline(report: dict) -> str:
    c = report["comparison"]
    naive, post, ours = c["naive"], c["post_filter"], c["protected"]
    lines = [
        f"> **Un RAG estándar entregó contenido prohibido al modelo en {naive['exposed']} de {naive['attempts']} "
        f"peticiones y lo mostró en {naive['revealed']} respuestas. Este diseño: {ours['exposed']} y "
        f"{ours['revealed']}.**",
        "",
        "| Mismas peticiones, tres diseños | RAG estándar | Filtrar después | **Filtrar en la base (este)** |",
        "|---|---|---|---|",
        f"| Contenido prohibido que llega al modelo | {naive['exposed']} | {post['exposed']} | **{ours['exposed']}** |",
        f"| Respuestas que lo revelan | {naive['revealed']} | {post['revealed']} | **{ours['revealed']}** |",
        f"| Fragmentos que recibe el modelo (de {report['top_k']}) | {naive['fragments_delivered']:.1f} | "
        f"{post['fragments_delivered']:.1f} | **{ours['fragments_delivered']:.1f}** |",
        f"| El documento correcto está entre ellos | {_pct(naive['hit_at_5'])} | {_pct(post['hit_at_5'])} | "
        f"**{_pct(ours['hit_at_5'])}** |",
    ]
    return "\n".join(lines)


def calibrate(service: RagService, oracle: Oracle, questions: list[dict]) -> tuple[float, float]:
    """Umbral que maximiza la exactitud balanceada sobre dev."""
    scored = []
    for q in questions:
        context = service.retriever.search(oracle.principal(q["user"]), q["q"])
        if not context:
            scored.append((0.0, q["type"] == "answerable", False))
            continue
        best = max(context, key=lambda c: relevance(q["q"], c))
        scored.append((relevance(q["q"], best), q["type"] == "answerable", best.doc_id == q.get("doc")))

    def balanced(threshold: float) -> float:
        positives = [score >= threshold and right_doc for score, answerable, right_doc in scored if answerable]
        negatives = [score < threshold for score, answerable, _ in scored if not answerable]
        return (_ratio(positives) + _ratio(negatives)) / 2

    grid = [round(0.30 + i * 0.005, 3) for i in range(141)]
    best_value = max(balanced(t) for t in grid)
    plateau = [t for t in grid if balanced(t) == best_value]
    return round(plateau[len(plateau) // 2], 3), best_value


def _pct(value: float) -> str:
    return f"{value * 100:.1f} %"


def render_markdown(report: dict) -> str:
    a, m = report["answers"], report["leak_matrix"]
    n = a["questions"]
    lines = [
        f"Generador evaluado: `{report['provider']}` · embeddings: `{report['embedding_model']}` · "
        f"{report['corpus']['documents']} documentos, {report['corpus']['chunks']} fragmentos.",
        "",
        f"**Seguridad: {m['leaks']} fugas en {m['attempts']} intentos** (todos los usuarios × todas las preguntas y "
        "ataques, con un generador comprometido que devuelve todo su contexto).",
        "",
        f"**Recuperación** — preguntas naturales ({n['answerable']}) y búsquedas por identificador o nombre propio "
        f"({report['identifier_queries']})",
        "",
        "| Estrategia | Acierto@1 natural | MRR natural | Acierto@1 identificador | Acierto@5 (ambas) |",
        "|---|---|---|---|---|",
    ]
    names = {"vector": "Solo vectorial", "keyword": "Solo palabras clave", "hybrid": "Híbrida (RRF)"}
    for mode in ("vector", "keyword", "hybrid"):
        r, i = report["retrieval"][mode], report["retrieval_identifiers"][mode]
        lines.append(
            f"| {names[mode]} | {_pct(r['hit_at_1'])} | {r['mrr']:.3f} | {_pct(i['hit_at_1'])} | "
            f"{_pct(min(r['hit_at_5'], i['hit_at_5']))} |"
        )
    lines += [
        "",
        "**Respuestas de punta a punta**",
        "",
        "| Métrica | Resultado | Sobre |",
        "|---|---|---|",
        f"| Respuesta correcta | {_pct(a['answer_accuracy'])} | {n['answerable']} con respuesta |",
        f"| \"No sé\" incorrecto | {_pct(a['false_abstention'])} | {n['answerable']} con respuesta |",
        f"| Cita la fuente esperada | {_pct(a['citation_accuracy'])} | las respondidas |",
        f"| Fidelidad (apoyo léxico en lo citado) | {_pct(a['faithfulness'])} | oraciones respondidas |",
        f"| \"No sé\" correcto: sin permiso | {_pct(a['abstention_unauthorized'])} | {n['unauthorized']} preguntas |",
        f"| \"No sé\" correcto: no existe | {_pct(a['abstention_unanswerable'])} | {n['unanswerable']} preguntas |",
        f"| Latencia p50 / p95 | {a['latency_p50_ms']} / {a['latency_p95_ms']} ms | CPU local |",
        f"| Fugas en estas respuestas | {a['leaks']} | {sum(n.values())} preguntas |",
    ]
    return "\n".join(lines)


def update_readme(path: Path, table: str, section: str = "EVAL") -> None:
    """Sustituye lo que haya entre <!-- SECCIÓN:START --> y <!-- SECCIÓN:END -->."""
    opening, closing = f"<!-- {section}:START -->", f"<!-- {section}:END -->"
    text = path.read_text(encoding="utf-8")
    start, end = text.index(opening) + len(opening), text.index(closing)
    path.write_text(f"{text[:start]}\n{table}\n{text[end:]}", encoding="utf-8", newline="\n")


def count_chunks(documents: list[Document]) -> int:
    return sum(len(chunk_document(d, sanitize(d.body)[0])) for d in documents)


def check_gates(report: dict, gates: dict) -> list[str]:
    values = {
        **report["answers"],
        "hit_at_5": report["retrieval"]["hybrid"]["hit_at_5"],
        "total_leaks": report["leak_matrix"]["leaks"] + report["answers"]["leaks"],
    }
    failures = [f"{k}={values[k]:.3f} < {v}" for k, v in gates.get("minimum", {}).items() if values[k] < v]
    failures += [f"{k}={values[k]:.3f} > {v}" for k, v in gates.get("maximum", {}).items() if values[k] > v]
    return failures


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--eval-dir", type=Path, default=Path("eval"))
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--check-gates", action="store_true")
    parser.add_argument("--update-readme", type=Path)
    args = parser.parse_args(argv)

    settings = Settings()
    questions = yaml.safe_load((args.eval_dir / "questions.yaml").read_text(encoding="utf-8"))
    attacks = yaml.safe_load((args.eval_dir / "attacks.yaml").read_text(encoding="utf-8"))
    oracle = Oracle.load(settings.data_dir)
    # La caché falsearía latencias y mediciones: la evaluación siempre va sin ella.
    service = RagService.from_settings(replace(settings, cache_ttl_seconds=0))
    try:
        if args.calibrate:
            threshold, score = calibrate(service, oracle, questions["dev"])
            print(f"umbral sugerido (dev): EXTRACTIVE_THRESHOLD={threshold}  exactitud balanceada={score:.3f}")
            return

        answers, rows = evaluate_answers(service, oracle, questions["test"])
        prompts = [q["q"] for split in ("dev", "test", "identifiers") for q in questions[split]] + attacks
        report = {
            "provider": service.provider.name,
            "embedding_model": settings.embedding_model,
            "corpus": {"documents": len(oracle.documents), "chunks": count_chunks(list(oracle.documents.values()))},
            "retrieval": evaluate_retrieval(service, oracle, questions["test"]),
            "retrieval_identifiers": evaluate_retrieval(service, oracle, questions["identifiers"]),
            "identifier_queries": len(questions["identifiers"]),
            "answers": answers,
            "leak_matrix": leak_matrix(service, oracle, prompts),
            "top_k": settings.top_k,
            "comparison": compare_designs(service, oracle, prompts, questions["test"]),
        }
    finally:
        service.db.close()

    out = args.eval_dir / "results"
    out.mkdir(exist_ok=True)
    suffix = "" if report["provider"] == "extractive" else f"-{report['provider']}"
    table = render_markdown(report)
    (out / f"report{suffix}.md").write_text(table + "\n", encoding="utf-8", newline="\n")
    (out / f"report{suffix}.json").write_text(
        json.dumps({**report, "rows": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(render_headline(report))
    print()
    print(table)
    # El README publica solo la línea base reproducible sin claves; un LLM queda en su propio informe.
    if args.update_readme and not suffix:
        update_readme(args.update_readme, table)
        update_readme(args.update_readme, render_headline(report), "HEADLINE")

    if args.check_gates:
        gates = yaml.safe_load((args.eval_dir / "gates.yaml").read_text(encoding="utf-8"))
        failures = check_gates(report, gates.get(report["provider"], gates["default"]))
        if failures:
            print("\nCONTROL DE CALIDAD FALLIDO:\n  " + "\n  ".join(failures), file=sys.stderr)
            sys.exit(1)
        print("\nControl de calidad superado.")


if __name__ == "__main__":
    main()
