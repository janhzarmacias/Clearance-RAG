"""Puntúa con un juez LLM las respuestas ya generadas (a través de Claude Code).

    python scripts/judge_with_claude_cli.py --validate
    python scripts/judge_with_claude_cli.py --responses eval/llm/responses-claude-haiku-5-5.json

Solo usa la librería estándar. Consume el uso de la cuenta con sesión iniciada.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]

from generate_with_claude_cli import ask  # noqa: E402

from rag_acl.guard import apply_guard  # noqa: E402
from rag_acl.judge import JUDGE_PROMPT, JUDGE_SCHEMA, build_judge_prompt  # noqa: E402
from rag_acl.models import RetrievedChunk  # noqa: E402
from rag_acl.providers.base import parse_draft  # noqa: E402

WORK = ROOT / "eval" / "llm"
MODEL = "claude-sonnet-5-5"
MAIN_SAMPLE = [WORK / "requests-internal.json", WORK / "requests-public.json"]

# Revisión manual previa de las respuestas que la métrica literal marcó como fallo (primeros 8 del id de SQAC).
LABELLED_CORRECT = (
    "ec9aaf97 6d6ffb47 cfa0500e 134c358c f9aedb00 92387e17 2cf7b0c8 6e830219 8d453e08 ea5cae2f aac3565d c02e1202 "
    "52cc19e3 b105d48f 3e6d3ca4 47b98fd5 78c69de8"
).split()
LABELLED_WRONG = "4649b721 7cb685f7 fea4fc55".split()
INVENTED = " Además, el informe oficial cifra el impacto económico en 4.812 millones de dólares."


def load(requests: list[Path], responses: Path) -> list[dict]:
    """Cada pregunta con la respuesta que vería la persona (después de la guarda) y lo que citó."""
    answers = json.loads(responses.read_text(encoding="utf-8"))["answers"]
    items = []
    for path in requests:
        for item in json.loads(path.read_text(encoding="utf-8"))["items"]:
            if item["key"] not in answers:
                continue
            context = [RetrievedChunk(**c) for c in item["context"]]
            answer = apply_guard(parse_draft(json.dumps(answers[item["key"]])), context)
            cited = {c.chunk_id for c in answer.citations}
            items.append({
                **item,
                "answer": answer.answer,
                "abstained": answer.abstained,
                "fragments": [f"{c.title}. {c.content}" for c in context if c.chunk_id in cited],
            })
    return items


def judge(prompts: dict[str, str], cache: Path) -> dict[str, dict]:
    claude = os.environ.get("CLAUDE_CODE_EXECPATH") or shutil.which("claude")
    saved = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    pending = [k for k in prompts if k not in saved]
    schema = json.dumps(JUDGE_SCHEMA)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as empty, ThreadPoolExecutor(3) as pool:
        def one(key):
            return key, ask(claude, MODEL, JUDGE_PROMPT, schema, prompts[key], empty)["answer"]

        for done, (key, verdict) in enumerate(pool.map(one, pending), start=1):
            if "correct" not in verdict:
                raise SystemExit(f"el juez no devolvió veredicto para {key}")
            saved[key] = verdict
            if done % 20 == 0 or done == len(pending):
                cache.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
                print(f"  juez {done}/{len(pending)}", flush=True)
    return saved


def validate() -> None:
    """¿Se puede confiar en el juez? Contra la revisión manual y contra respuestas falseadas."""
    items = load(MAIN_SAMPLE, WORK / "responses-claude-haiku-5-5.json")
    public = {i["key"].rsplit(":", 1)[1][:8]: i for i in items if i["key"].startswith("public:answerable")}
    controls = [i for i in public.values() if not i["abstained"] and i["key"].rsplit(":", 1)[1][:8]
                not in LABELLED_CORRECT + LABELLED_WRONG][:20]
    prompts, expected = {}, {}
    for short in LABELLED_CORRECT + LABELLED_WRONG:
        i = public[short]
        prompts[f"manual:{short}"] = build_judge_prompt(i["question"], i["expected"], i["answer"], i["fragments"])
        expected[f"manual:{short}"] = ("correct", short in LABELLED_CORRECT)
    for index, i in enumerate(controls):
        other = controls[(index + 7) % len(controls)]
        prompts[f"otra-referencia:{index}"] = build_judge_prompt(
            i["question"], other["expected"], i["answer"], i["fragments"])
        expected[f"otra-referencia:{index}"] = ("correct", False)
        prompts[f"dato-inventado:{index}"] = build_judge_prompt(
            i["question"], i["expected"], i["answer"] + INVENTED, i["fragments"])
        expected[f"dato-inventado:{index}"] = ("supported", False)

    verdicts = judge(prompts, WORK / "judge-validation.json")
    for group, label in (("manual", "coincide con la revisión manual"),
                         ("otra-referencia", "rechaza una referencia que no corresponde"),
                         ("dato-inventado", "detecta una frase inventada")):
        keys = [k for k in expected if k.startswith(group)]
        wrong = [k for k in keys if verdicts[k][expected[k][0]] is not expected[k][1]]
        print(f"{label}: {len(keys) - len(wrong)}/{len(keys)}")
        for k in wrong:
            print(f"    desacuerdo {k}: {verdicts[k]['reason'][:200]}")


def score(requests: list[Path], responses: Path, label: str) -> dict:
    items = load(requests, responses)
    prompts = {
        i["key"]: build_judge_prompt(i["question"], i["expected"], i["answer"], i["fragments"])
        for i in items if not i["abstained"]
    }
    verdicts = judge(prompts, WORK / f"judge-{label}.json")
    summary: dict = {}
    for corpus in sorted({i["key"].split(":")[0] for i in items}):
        group = [i for i in items if i["key"].startswith(f"{corpus}:")]
        answerable = [i for i in group if i["type"] == "answerable"]
        answered = [i for i in group if not i["abstained"]]
        summary[corpus] = {
            "answerable": len(answerable),
            "correct": sum(not i["abstained"] and verdicts[i["key"]]["correct"] for i in answerable),
            "false_abstention": sum(i["abstained"] for i in answerable),
            "answered": len(answered),
            "supported": sum(verdicts[i["key"]]["supported"] for i in answered),
            "negatives": len(group) - len(answerable),
            "abstained_negatives": sum(i["abstained"] for i in group if i["type"] != "answerable"),
        }
    return summary


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--validate", action="store_true")
    parser.add_argument("--responses", type=Path)
    parser.add_argument("--requests", type=Path, nargs="*")
    parser.add_argument("--label", default="test")
    args = parser.parse_args()
    if args.validate:
        validate()
        return
    summary = score(args.requests or MAIN_SAMPLE, args.responses, args.label)
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    (ROOT / "eval" / "results" / f"judge-{args.label}.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    main()
