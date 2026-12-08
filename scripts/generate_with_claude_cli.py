"""Paso 2 de rag_acl.llm_sample: envía cada petición a Claude Code en modo no interactivo.

    python scripts/generate_with_claude_cli.py --model claude-haiku-5-5

Requiere Claude Code con sesión iniciada. Consume el uso de esa cuenta. Se puede reanudar:
las respuestas ya obtenidas no se vuelven a pedir.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

WORK = Path(__file__).resolve().parents[1] / "eval" / "llm"


def ask(claude: str, model: str, system: str, schema: str, prompt: str, cwd: str) -> dict:
    # Aislado: sin herramientas, sin servidores MCP, sin ajustes ni memoria del proyecto.
    command = [
        claude, "-p", "--model", model, "--system-prompt", system, "--json-schema", schema,
        "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence",
        "--output-format", "json",
    ]
    result = subprocess.run(
        command, cwd=cwd, input=prompt, capture_output=True, text=True, encoding="utf-8", timeout=180
    )
    data = json.loads(result.stdout)
    data = data[-1] if isinstance(data, list) else data
    if data.get("is_error"):
        raise RuntimeError(str(data.get("result"))[:200])
    used = list(data.get("modelUsage") or {})
    if used and model not in used:
        raise RuntimeError(f"respondió otro modelo: {used}")
    # Un rechazo o una salida sin estructura queda vacío: al puntuar cuenta como "no sé", como en la API.
    answer = data.get("structured_output") or {}
    return {"answer": answer, "duration_ms": data.get("duration_ms", 0)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--requests", type=Path, nargs="*", help="por defecto, los de la muestra principal")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    claude = os.environ.get("CLAUDE_CODE_EXECPATH") or shutil.which("claude")
    if not claude:
        raise SystemExit("no encontré Claude Code")

    target = args.out or WORK / f"responses-{args.model}.json"
    saved = json.loads(target.read_text(encoding="utf-8")) if target.exists() else {"model": args.model, "answers": {}}
    pending = []
    for path in args.requests or [WORK / "requests-internal.json", WORK / "requests-public.json"]:
        data = json.loads(path.read_text(encoding="utf-8"))
        schema = json.dumps(data["schema"])
        pending += [(i["key"], data["system"], schema, i["prompt"])
                    for i in data["items"] if i["key"] not in saved["answers"]]
    print(f"pendientes: {len(pending)}", flush=True)

    failures, started = [], time.monotonic()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as empty, ThreadPoolExecutor(args.workers) as pool:
        futures = {pool.submit(ask, claude, args.model, s, sc, p, empty): key for key, s, sc, p in pending}
        for done, future in enumerate(as_completed(futures), start=1):
            try:
                saved["answers"][futures[future]] = future.result()["answer"] or {
                    "sufficient": False, "answer": "", "citations": [],
                }
            except Exception as error:
                failures.append((futures[future], str(error)[:200]))
            if done % 20 == 0 or done == len(futures):
                target.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
                print(f"{done}/{len(futures)} · fallos: {len(failures)}", flush=True)
            if len(failures) >= 8:
                for f in futures:
                    f.cancel()
                break
    target.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
    print(f"respuestas guardadas: {len(saved['answers'])} en {time.monotonic() - started:.0f} s")
    for key, error in failures[:5]:
        print("fallo:", key, error)
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
