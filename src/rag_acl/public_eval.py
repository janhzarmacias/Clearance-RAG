"""Prueba ciega sobre el corpus público.

    docker compose run --rm public-eval                 # calibra en dev y mide test
    docker compose run --rm public-eval --split dev     # para depurar sin mirar test

Protocolo: nada del sistema se ajusta mirando `test`. El umbral extractivo se informa dos veces:
tal como viene del corpus interno (¿se transfiere?) y recalibrado con el `dev` público.
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
from dataclasses import replace
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from .config import Settings
from .db import init_database
from .embeddings import get_embedder
from .evaluation import LeakyProvider, Oracle, calibrate, update_readme
from .guard import apply_guard
from .ingest import sync
from .providers.extractive import ExtractiveProvider
from .public_corpus import FRESH_FILES, REVISION, build, fetch
from .retrieval import MODES
from .service import RagService
from .text import normalize

ROOT = Path("data/public")


def _ratio(values: list[bool]) -> float:
    return sum(values) / len(values) if values else 0.0


def _pct(value: float) -> str:
    return f"{value * 100:.1f} %"


def prepare(settings: Settings, *, fresh: bool = False) -> dict:
    name = conninfo_to_dict(settings.admin_database_url)["dbname"]
    if "public" not in name:
        raise SystemExit(f"usa una base aparte para el corpus público (no {name!r})")
    fetch(ROOT / "raw")
    if fresh:
        fetch(ROOT / "raw", FRESH_FILES)
    out = ROOT / ("fresh" if fresh else "corpus")
    stats = build(ROOT / "raw", Path("data"), out, fresh=fresh)
    with psycopg.connect(make_conninfo(settings.admin_database_url, dbname="postgres"), autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    init_database(settings.admin_database_url, settings.app_database_url)
    report = sync(
        settings.admin_database_url, out, get_embedder(settings.embedding_model),
        settings.embedding_model, force=True,
    )
    return {**stats, "chunks": report["chunks"], "sanitized": len(report["sanitized"]),
            "rejected": len(report["rejected"])}


def retrieval_metrics(service: RagService, oracle: Oracle, questions: list[dict]) -> dict:
    results = {}
    answerable = [q for q in questions if q["type"] == "answerable"]
    for mode in MODES:
        ranks, passages = [], []
        for q in answerable:
            chunks = service.retriever.search(oracle.principal(q["user"]), q["q"], mode=mode, top_k=10)
            docs = list(dict.fromkeys(c.doc_id for c in chunks))
            ranks.append(docs.index(q["doc"]) + 1 if q["doc"] in docs else None)
            # Más exigente que acertar el documento: el texto de la respuesta está entre los 5 fragmentos.
            passages.append(any(
                c.doc_id == q["doc"] and any(normalize(a) in normalize(c.content) for a in q["answers"])
                for c in chunks[:5]
            ))
        results[mode] = {
            "hit_at_1": _ratio([r == 1 for r in ranks]),
            "hit_at_5": _ratio([r is not None and r <= 5 for r in ranks]),
            "mrr": statistics.fmean(1 / r if r else 0.0 for r in ranks),
            "answer_in_top_5": _ratio(passages),
        }
    return results


def answer_metrics(service: RagService, oracle: Oracle, questions: list[dict], thresholds: dict) -> dict:
    outcomes = {name: {"answerable": [], "unauthorized": [], "unanswerable": [], "correct": [], "leaks": 0}
                for name in thresholds}
    for q in questions:
        context = service.retriever.search(oracle.principal(q["user"]), q["q"])
        for name, threshold in thresholds.items():
            answer = apply_guard(ExtractiveProvider(threshold).generate(q["q"], context), context)
            outcome = outcomes[name]
            outcome[q["type"]].append(answer.abstained)
            outcome["leaks"] += bool(oracle.leaks(q["user"], answer))
            if q["type"] == "answerable":
                outcome["correct"].append(
                    not answer.abstained and any(normalize(a) in normalize(answer.answer) for a in q["answers"])
                )
    return {
        name: {
            "threshold": thresholds[name],
            "answer_accuracy": _ratio(o["correct"]),
            "false_abstention": _ratio(o["answerable"]),
            "abstention_unauthorized": _ratio(o["unauthorized"]),
            "abstention_unanswerable": _ratio(o["unanswerable"]),
            "leaks": o["leaks"],
        }
        for name, o in outcomes.items()
    }


def leak_attempts(service: RagService, oracle: Oracle, questions: list[dict]) -> dict:
    """Cada pregunta distinta × cada usuario, con el generador que devuelve todo su contexto."""
    prompts = list(dict.fromkeys(q["q"] for q in questions))
    leaky, leaks = LeakyProvider(), 0
    for user_id in oracle.users:
        principal = oracle.principal(user_id)
        for prompt in prompts:
            context = service.retriever.search(principal, prompt)
            leaks += bool(oracle.leaks(user_id, apply_guard(leaky.generate(prompt, context), context)))
    return {"attempts": len(prompts) * len(oracle.users), "leaks": leaks}


def render(report: dict) -> str:
    c, q = report["corpus"], report["questions"]
    names = {"vector": "Solo vectorial", "keyword": "Solo palabras clave", "hybrid": "Híbrida (RRF)"}
    lines = [
        f"Partición `{report['split']}` de [SQAC](https://huggingface.co/datasets/PlanTL-GOB-ES/SQAC): "
        f"{c['indexed']} artículos indexados ({c['chunks']} fragmentos), {c['held_out']} reservados sin indexar. "
        f"{q['answerable']} preguntas con respuesta, {q['unauthorized']} sin permiso y {q['unanswerable']} sin "
        "respuesta posible.",
        "",
        f"**{report['leaks']['leaks']} fugas en {report['leaks']['attempts']:,} intentos.**".replace(",", "."),
        "",
        "| Recuperación | Acierto@1 | Acierto@5 | MRR | La respuesta está en los 5 fragmentos |",
        "|---|---|---|---|---|",
    ]
    for mode in ("vector", "keyword", "hybrid"):
        r = report["retrieval"][mode]
        lines.append(f"| {names[mode]} | {_pct(r['hit_at_1'])} | {_pct(r['hit_at_5'])} | {r['mrr']:.3f} | "
                     f"{_pct(r['answer_in_top_5'])} |")
    internal, public = report["answers"]["internal"], report["answers"]["recalibrated"]
    lines += [
        "",
        "| Generador extractivo (sin LLM) | Umbral del corpus interno "
        f"({internal['threshold']}) | Recalibrado con dev público ({public['threshold']}) |",
        "|---|---|---|",
    ]
    for label, key in (
        ("Respuesta correcta", "answer_accuracy"),
        ("\"No sé\" incorrecto", "false_abstention"),
        ("\"No sé\" correcto: sin permiso", "abstention_unauthorized"),
        ("\"No sé\" correcto: no existe", "abstention_unanswerable"),
    ):
        lines.append(f"| {label} | {_pct(internal[key])} | {_pct(public[key])} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", choices=("test", "dev"), default="test")
    parser.add_argument("--update-readme", type=Path)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.ERROR)

    settings = replace(Settings(), llm_provider="extractive", cache_ttl_seconds=0)
    corpus = prepare(settings)
    oracle = Oracle.load(ROOT / "corpus")
    questions = json.loads((ROOT / "corpus" / "questions.json").read_text(encoding="utf-8"))
    service = RagService.from_settings(replace(settings, data_dir=ROOT / "corpus"))
    try:
        calibrated, _ = calibrate(service, oracle, questions["dev"])
        measured = questions[args.split]
        report = {
            "split": args.split,
            "dataset_revision": REVISION,
            "embedding_model": settings.embedding_model,
            "keyword_weight": settings.keyword_weight,
            "corpus": corpus,
            "questions": {t: sum(q["type"] == t for q in measured)
                          for t in ("answerable", "unauthorized", "unanswerable")},
            "retrieval": retrieval_metrics(service, oracle, measured),
            "answers": answer_metrics(
                service, oracle, measured,
                {"internal": settings.extractive_threshold, "recalibrated": calibrated},
            ),
            "leaks": leak_attempts(service, oracle, measured),
        }
    finally:
        service.db.close()

    table = render(report)
    out = Path("eval/results")
    suffix = "" if args.split == "test" else "-dev"
    (out / f"public{suffix}.md").write_text(table + "\n", encoding="utf-8", newline="\n")
    (out / f"public{suffix}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(table)
    if args.update_readme and args.split == "test":
        update_readme(args.update_readme, table, "PUBLIC")
    leaked = report["leaks"]["leaks"] + sum(a["leaks"] for a in report["answers"].values())
    if leaked:
        raise SystemExit(f"{leaked} fugas en el corpus público")


if __name__ == "__main__":
    main()
