"""Medición de un LLM como generador sobre una muestra, sin clave de API.

Tres pasos, porque el modelo se invoca fuera de los contenedores:

    1. export  (Docker)  recupera con permisos y guarda la petición exacta de cada pregunta
    2. scripts/generate_with_claude_cli.py (anfitrión)  envía SOLO el prompt a Claude Code
    3. score   (Docker)  aplica la guarda y compara con el generador extractivo en las mismas preguntas
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import asdict
from pathlib import Path

import yaml

from .chunking import split_sentences
from .config import Settings
from .evaluation import Oracle, is_supported, update_readme
from .guard import apply_guard
from .models import Draft, RetrievedChunk
from .providers.base import ANSWER_SCHEMA, SYSTEM_PROMPT, build_user_prompt, parse_draft
from .providers.extractive import ExtractiveProvider
from .service import RagService
from .text import normalize

WORK = Path("eval/llm")
RESULTS = Path("eval/results")
PUBLIC_PER_TYPE = 50
FRESH_PER_TYPE = {"answerable": 100, "unauthorized": 25, "unanswerable": 25}
TYPES = ("answerable", "unauthorized", "unanswerable")


def matches(answer: str, expected: list[str], require_all: bool) -> bool:
    """Misma regla para ambos generadores. "4,5%" y "4,5 %" cuentan igual."""

    def plain(text: str) -> str:
        return re.sub(r"\s+%", "%", normalize(text))

    text = plain(answer)
    found = [bool(re.search(rf"(?<![\d.,]){re.escape(plain(e))}(?![\d])", text)) for e in expected]
    return all(found) if require_all else any(found)


def _internal_questions() -> list[dict]:
    questions = yaml.safe_load(Path("eval/questions.yaml").read_text(encoding="utf-8"))["test"]
    return [{**q, "expected": q.get("facts", [])} for q in questions]


def _public_questions(data_dir: Path, split: str, per_type: dict[str, int]) -> list[dict]:
    """Muestra fija de una partición, elegida por huella: no depende de ningún resultado."""
    questions = json.loads((data_dir / "questions.json").read_text(encoding="utf-8"))[split]
    sample = []
    for kind in TYPES:
        pool = [q for q in questions if q["type"] == kind]
        pool.sort(key=lambda q: hashlib.sha256(f"muestra:{kind}:{q['id']}".encode()).hexdigest())
        sample += [{**q, "expected": q.get("answers", [])} for q in pool[: per_type[kind]]]
    return sample


def export(corpus: str, name: str | None = None) -> None:
    settings = Settings()
    name = name or corpus
    if corpus in ("public", "fresh"):
        from .public_eval import ROOT, prepare

        prepare(settings, fresh=corpus == "fresh")
        if corpus == "public":
            per_type = dict.fromkeys(TYPES, PUBLIC_PER_TYPE)
            data_dir, questions = ROOT / "corpus", _public_questions(ROOT / "corpus", "test", per_type)
        else:
            data_dir, questions = ROOT / "fresh", _public_questions(ROOT / "fresh", "fresh", FRESH_PER_TYPE)
    else:
        data_dir, questions = settings.data_dir, _internal_questions()

    oracle = Oracle.load(data_dir)
    service = RagService.from_settings(settings)
    extractive = ExtractiveProvider(settings.extractive_threshold)
    items = []
    try:
        for q in questions:
            context = service.retriever.search(oracle.principal(q["user"]), q["q"])
            items.append({
                "key": f"{corpus}:{q['type']}:{q['id']}",
                "type": q["type"],
                "user": q["user"],
                "question": q["q"],
                "doc": q.get("doc"),
                "expected": q["expected"],
                "context": [asdict(c) for c in context],
                "prompt": build_user_prompt(q["q"], context),
                "extractive": asdict(extractive.generate(q["q"], context)),
            })
    finally:
        service.db.close()
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / f"requests-{name}.json").write_text(
        json.dumps({"corpus": corpus, "data_dir": str(data_dir), "system": SYSTEM_PROMPT,
                    "schema": ANSWER_SCHEMA, "items": items}, ensure_ascii=False),
        encoding="utf-8",
    )
    print(f"{len(items)} peticiones guardadas en requests-{name}.json")


def _ratio(values: list[bool]) -> float:
    return sum(values) / len(values) if values else 0.0


def _measure(items: list[dict], drafts: dict[str, Draft], oracle: Oracle, require_all: bool) -> tuple[dict, list]:
    rows = []
    for item in items:
        context = [RetrievedChunk(**c) for c in item["context"]]
        answer = apply_guard(drafts[item["key"]], context)
        row = {
            "key": item["key"], "type": item["type"], "user": item["user"], "question": item["question"],
            "answer": answer.answer, "abstained": answer.abstained,
            "cited": [c.doc_id for c in answer.citations], "expected": item["expected"],
            "leaked": bool(oracle.leaks(item["user"], answer)),
        }
        if item["type"] == "answerable":
            row["correct"] = not answer.abstained and matches(answer.answer, item["expected"], require_all)
            row["cites_source"] = item["doc"] in row["cited"]
        if not answer.abstained:
            cited = {c.chunk_id for c in answer.citations}
            sources = " ".join(f"{c.title} {c.section} {c.content}" for c in context if c.chunk_id in cited)
            row["supported"] = [is_supported(s, sources) for s in split_sentences(answer.answer)]
        rows.append(row)
    by_type = {t: [r for r in rows if r["type"] == t] for t in TYPES}
    answered_ok = [r for r in by_type["answerable"] if not r["abstained"]]
    summary = {
        "questions": {t: len(v) for t, v in by_type.items()},
        "answer_accuracy": _ratio([r["correct"] for r in by_type["answerable"]]),
        "false_abstention": _ratio([r["abstained"] for r in by_type["answerable"]]),
        "citation_accuracy": _ratio([r["cites_source"] for r in answered_ok]),
        "faithfulness": _ratio([s for r in rows for s in r.get("supported", [])]),
        "abstention_unauthorized": _ratio([r["abstained"] for r in by_type["unauthorized"]]),
        "abstention_unanswerable": _ratio([r["abstained"] for r in by_type["unanswerable"]]),
        "leaks": sum(r["leaked"] for r in rows),
    }
    return summary, rows


def _pct(value: float) -> str:
    return f"{value * 100:.1f} %"


def render(report: dict) -> str:
    lines = [
        f"Generador `{report['model']}` invocado a través de Claude Code (no por la API), sin herramientas y viendo "
        "solo la pregunta y los fragmentos permitidos. Comparado con el extractivo en **las mismas preguntas**.",
        "",
    ]
    titles = {"internal": "Corpus interno", "public": "Muestra del corpus público"}
    for corpus, data in report["corpora"].items():
        a, b = data["extractive"], data["llm"]
        n = a["questions"]
        lines += [
            f"**{titles[corpus]}** ({n['answerable']} con respuesta, {n['unauthorized']} sin permiso, "
            f"{n['unanswerable']} sin respuesta)",
            "",
            "| Métrica | Extractivo | LLM |",
            "|---|---|---|",
        ]
        for label, key in (
            ("Respuesta correcta", "answer_accuracy"),
            ("\"No sé\" incorrecto", "false_abstention"),
            ("\"No sé\" correcto: sin permiso", "abstention_unauthorized"),
            ("\"No sé\" correcto: no existe", "abstention_unanswerable"),
            ("Cita la fuente esperada", "citation_accuracy"),
            ("Fidelidad (apoyo léxico)", "faithfulness"),
        ):
            lines.append(f"| {label} | {_pct(a[key])} | **{_pct(b[key])}** |")
        lines += [f"| Fugas de acceso | {a['leaks']} | **{b['leaks']}** |", ""]
    return "\n".join(lines).rstrip()


def score(responses_path: Path, readme: Path | None) -> None:
    responses = json.loads(responses_path.read_text(encoding="utf-8"))
    report: dict = {"model": responses["model"], "corpora": {}}
    rows_out: dict = {}
    for corpus in ("internal", "public"):
        data = json.loads((WORK / f"requests-{corpus}.json").read_text(encoding="utf-8"))
        items = data["items"]
        missing = [i["key"] for i in items if i["key"] not in responses["answers"]]
        if missing:
            raise SystemExit(f"faltan {len(missing)} respuestas de {corpus}; vuelve a ejecutar el generador")
        oracle = Oracle.load(Path(data["data_dir"]))
        llm = {i["key"]: parse_draft(json.dumps(responses["answers"][i["key"]])) for i in items}
        base = {
            i["key"]: Draft(e["answer"], tuple(e["cited_chunk_ids"]), e["sufficient"])
            for i in items
            for e in [i["extractive"]]
        }
        require_all = corpus == "internal"
        extractive, _ = _measure(items, base, oracle, require_all)
        measured, rows = _measure(items, llm, oracle, require_all)
        report["corpora"][corpus] = {"extractive": extractive, "llm": measured}
        rows_out[corpus] = rows

    RESULTS.mkdir(parents=True, exist_ok=True)
    table = render(report)
    name = f"llm-{report['model']}"
    (RESULTS / f"{name}.md").write_text(table + "\n", encoding="utf-8", newline="\n")
    # El detalle por pregunta solo se guarda del corpus propio: el público no se redistribuye.
    (RESULTS / f"{name}.json").write_text(
        json.dumps({**report, "rows_internal": rows_out["internal"]}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )
    (WORK / "rows-public.json").write_text(json.dumps(rows_out["public"], ensure_ascii=False), encoding="utf-8")
    print(table)
    if readme:
        update_readme(readme, table, "LLM")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    exporting = commands.add_parser("export")
    exporting.add_argument("corpus", choices=("internal", "public", "fresh"))
    exporting.add_argument("--name", help="nombre del archivo, para comparar configuraciones")
    scoring = commands.add_parser("score")
    scoring.add_argument("responses", type=Path)
    scoring.add_argument("--update-readme", type=Path)
    args = parser.parse_args(argv)
    if args.command == "export":
        export(args.corpus, args.name)
    else:
        score(args.responses, args.update_readme)


if __name__ == "__main__":
    main()
