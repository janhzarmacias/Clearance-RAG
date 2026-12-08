"""Corpus público con preguntas que no escribió el autor de este proyecto.

SQAC (Spanish Question Answering Corpus, PlanTL, CC BY-SA 4.0): artículos de Wikipedia, Wikinews y
AnCora con preguntas redactadas por hablantes nativos. Sus particiones `dev` y `test` son de sus
autores. Los permisos son simulados y se asignan por huella del título, no a mano.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import urllib.request
from pathlib import Path

import yaml

from .corpus import load_users

REVISION = "f9928e8819596a601b8887cc5f8598b15d589a82"
BASE_URL = f"https://huggingface.co/datasets/PlanTL-GOB-ES/SQAC/resolve/{REVISION}"
FILES = {
    "dev.json": "ec748f222626e5081a34193ca469bcf8112092837678a6948a2d6ae7d6629d1a",
    "test.json": "af84d20d4afeba9a6936c3c7d8b5f577a15af5461c8f0e29f94286bb2205b18d",
}
# Partición `train`: no se usa para entrenar nada aquí; es una reserva de preguntas nunca vistas para confirmar.
FRESH_FILES = {"train.json": "1d5c76176646e2ae7bdcd8b5ec6f18349102a9363aa25ad7d0e48262d7480d43"}
FRESH_ARTICLES = 300
HELD_OUT_PERCENT = 15

# (hasta el percentil, clasificación, roles)
PROFILES = [
    (50, "interno", ["empleado"]),
    (60, "interno", ["ingenieria", "admin"]),
    (70, "interno", ["soporte", "admin"]),
    (80, "confidencial", ["finanzas", "gerente_finanzas", "admin"]),
    (90, "confidencial", ["rrhh", "admin"]),
    (100, "restringido", ["gerente_finanzas"]),
]


def _number(*parts: str) -> int:
    return int(hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:12], 16)


def fetch(raw_dir: Path, files: dict[str, str] = FILES) -> None:
    """Descarga fijada a una revisión y verificada: los resultados no cambian si el origen cambia."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    for name, expected in files.items():
        target = raw_dir / name
        if not target.exists():
            request = urllib.request.Request(f"{BASE_URL}/{name}", headers={"User-Agent": "rag-acl-eval"})
            with urllib.request.urlopen(request, timeout=120) as response:
                target.write_bytes(response.read())
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual != expected:
            raise RuntimeError(f"{name}: la suma de verificación no coincide ({actual})")


def build(raw_dir: Path, base_data_dir: Path, out_dir: Path, *, fresh: bool = False) -> dict:
    """Convierte SQAC al formato de este proyecto: documentos con permisos y preguntas etiquetadas."""
    shutil.rmtree(out_dir, ignore_errors=True)
    (out_dir / "documents").mkdir(parents=True)
    for name in ("policy.yaml", "users.yaml"):
        shutil.copy(base_data_dir / name, out_dir / name)
    users = load_users(out_dir)

    splits = {name: json.loads((raw_dir / f"{name}.json").read_text(encoding="utf-8"))["data"]
              for name in ("dev", "test")}
    if fresh:
        # Artículos que no aparecen en dev ni test, elegidos por huella. Dev y test quedan como distractores.
        seen = {a["title"] for data in splits.values() for a in data}
        train = json.loads((raw_dir / "train.json").read_text(encoding="utf-8"))["data"]
        unseen = sorted({a["title"] for a in train} - seen, key=lambda t: _number("fresh", t))[:FRESH_ARTICLES]
        splits["fresh"] = [a for a in train if a["title"] in set(unseen)]
    articles: dict[str, list[str]] = {}
    for data in splits.values():
        for article in data:
            paragraphs = articles.setdefault(article["title"], [])
            paragraphs += [p["context"] for p in article["paragraphs"] if p["context"] not in paragraphs]

    documents = {}
    for index, title in enumerate(sorted(articles), start=1):
        held_out = _number("held", title) % 100 < HELD_OUT_PERCENT
        bucket = _number("acl", title) % 100
        classification, roles = next((c, r) for limit, c, r in PROFILES if bucket < limit)
        doc_id = f"PUB-{index:04d}"
        documents[title] = (doc_id, roles, held_out)
        if held_out:
            continue
        header = yaml.safe_dump(
            {"id": doc_id, "title": title.replace("_", " "), "department": "publico",
             "classification": classification, "allowed_roles": roles},
            allow_unicode=True, sort_keys=False,
        )
        body = "\n\n".join(f"## Fragmento {n}\n\n{text.strip()}" for n, text in enumerate(articles[title], start=1))
        (out_dir / "documents" / f"{doc_id.lower()}.md").write_text(
            f"---\n{header}---\n\n{body}\n", encoding="utf-8", newline="\n"
        )

    questions: dict[str, list[dict]] = {}
    for split, data in splits.items():
        rows = questions[split] = []
        for article in data:
            doc_id, roles, held_out = documents[article["title"]]
            readers = [u.id for u in users if set(u.roles) & set(roles)]
            others = [u.id for u in users if u.id not in readers]
            for paragraph in article["paragraphs"]:
                for qa in paragraph["qas"]:
                    base = {"id": qa["id"], "q": qa["question"]}
                    pick = _number("user", qa["id"])
                    if held_out:
                        rows.append({**base, "type": "unanswerable", "user": users[pick % len(users)].id})
                        continue
                    answers = [a["text"] for a in qa["answers"]]
                    rows.append({**base, "type": "answerable", "user": readers[pick % len(readers)],
                                 "doc": doc_id, "answers": answers})
                    if others:
                        rows.append({**base, "type": "unauthorized", "user": others[pick % len(others)],
                                     "doc": doc_id})
    (out_dir / "questions.json").write_text(json.dumps(questions, ensure_ascii=False), encoding="utf-8")
    return {
        "articles": len(articles),
        "indexed": sum(not held for _, _, held in documents.values()),
        "held_out": sum(held for _, _, held in documents.values()),
    }
