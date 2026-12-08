"""Latencia bajo carga contra la API en marcha (modo demo).

    docker compose run --rm loadtest --label sin-cache

Escribe eval/results/load-<etiqueta>.json y regenera eval/results/load.md con todas las etiquetas.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import time
from pathlib import Path

import httpx2
import yaml

from .evaluation import update_readme

RESULTS = Path("eval/results")
_STAGE = re.compile(r'^rag_stage_seconds_(sum|count)\{stage="(\w+)"\} ([\d.e+-]+)$', re.M)
STAGES = ("embed", "sql", "generate", "guard", "audit")


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * fraction))]


async def stage_totals(client: httpx2.AsyncClient) -> dict:
    totals: dict = {}
    for kind, name, value in _STAGE.findall((await client.get("/metrics")).text):
        totals.setdefault(name, {})[kind] = float(value)
    return totals


async def run_level(client, requests: list[tuple[str, str]], concurrency: int) -> dict:
    pending = iter(requests)
    latencies: list[float] = []
    errors = 0

    async def worker() -> None:
        nonlocal errors
        for token, question in pending:
            start = time.perf_counter()
            try:
                response = await client.post(
                    "/ask", json={"question": question}, headers={"Authorization": f"Bearer {token}"}
                )
                response.raise_for_status()
                latencies.append((time.perf_counter() - start) * 1000)
            except httpx2.HTTPError:
                errors += 1

    before = await stage_totals(client)
    started = time.perf_counter()
    await asyncio.gather(*(worker() for _ in range(concurrency)))
    elapsed = time.perf_counter() - started
    after = await stage_totals(client)

    stages = {}
    for name in STAGES:
        count = after.get(name, {}).get("count", 0) - before.get(name, {}).get("count", 0)
        total = after.get(name, {}).get("sum", 0) - before.get(name, {}).get("sum", 0)
        stages[name] = round(total / count * 1000, 1) if count else 0.0
    return {
        "concurrency": concurrency,
        "requests": len(requests),
        "errors": errors,
        "rps": round(len(latencies) / elapsed, 1),
        "p50_ms": round(percentile(latencies, 0.50)),
        "p95_ms": round(percentile(latencies, 0.95)),
        "p99_ms": round(percentile(latencies, 0.99)),
        "stage_mean_ms": stages,
    }


async def run(url: str, levels: list[int], total: int) -> list[dict]:
    questions = yaml.safe_load(Path("eval/questions.yaml").read_text(encoding="utf-8"))
    pool = [q for split in ("dev", "test") for q in questions[split]]
    limits = httpx2.Limits(max_connections=max(levels), max_keepalive_connections=max(levels))
    async with httpx2.AsyncClient(base_url=url, timeout=60, limits=limits) as client:
        tokens = {}
        for user in sorted({q["user"] for q in pool}):
            response = await client.post("/demo/token", json={"user_id": user})
            response.raise_for_status()
            tokens[user] = response.json()["access_token"]
        requests = [(tokens[q["user"]], q["q"]) for q in (pool * (total // len(pool) + 1))[:total]]
        await run_level(client, requests[: len(pool)], 4)  # calentamiento, no se informa
        return [await run_level(client, requests, level) for level in levels]


def render() -> str:
    runs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(RESULTS.glob("load-*.json"), reverse=True)]
    lines = [f"Máquina de la medición: {runs[0]['cpus']} CPU, un solo proceso de la API, generador extractivo "
             "(no incluye la latencia de un LLM).", ""]
    lines += [
        "| Escenario | Concurrencia | Peticiones/s | p50 | p95 | p99 | Errores |",
        "|---|---|---|---|---|---|---|",
    ]
    for run_ in runs:
        for level in run_["levels"]:
            lines.append(
                f"| {run_['label']} | {level['concurrency']} | {level['rps']} | {level['p50_ms']} ms | "
                f"{level['p95_ms']} ms | {level['p99_ms']} ms | {level['errors']} |"
            )
    cold = next((r for r in runs if r["label"] == "sin-cache"), None)
    if cold:
        lines += ["", "Tiempo medio por etapa sin caché, configuración por defecto (ms), para ver dónde se va:", "",
                  "| Concurrencia | " + " | ".join(("Embedding", "SQL", "Generar", "Guarda", "Auditoría")) + " |",
                  "|---|---|---|---|---|---|"]
        for level in cold["levels"]:
            stages = level["stage_mean_ms"]
            lines.append(f"| {level['concurrency']} | " + " | ".join(str(stages[s]) for s in STAGES) + " |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://api:8000")
    parser.add_argument("--label", required=True)
    parser.add_argument("--levels", default="1,8,32")
    parser.add_argument("--requests", type=int, default=400)
    parser.add_argument("--update-readme", type=Path)
    args = parser.parse_args(argv)

    levels = asyncio.run(run(args.url, [int(x) for x in args.levels.split(",")], args.requests))
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"load-{args.label}.json").write_text(
        json.dumps({"label": args.label, "cpus": os.cpu_count(), "levels": levels}, indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )
    table = render()
    (RESULTS / "load.md").write_text(table + "\n", encoding="utf-8", newline="\n")
    print(table)
    if args.update_readme:
        update_readme(args.update_readme, table, "LOAD")
    if any(level["errors"] for level in levels):
        raise SystemExit("hubo peticiones con error")


if __name__ == "__main__":
    main()
