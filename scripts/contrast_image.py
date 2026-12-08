"""Genera docs/img/contraste.png desde eval/results/report.json (resultados reales, no maquetados).

    python scripts/contrast_image.py
"""

from __future__ import annotations

import html
import json
import tempfile
from pathlib import Path

from capture_demo import OUTPUT, capture, find_browser

ROOT = Path(__file__).resolve().parents[1]

STYLE = """
body{margin:0;padding:30px 34px;background:#f6f7f9;color:#1b2330;font:16px/1.5 system-ui,"Segoe UI",sans-serif}
h1{margin:0 0 4px;font-size:23px} p.q{margin:0 0 20px;color:#5c6675}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:20px}
.card{background:#fff;border:1px solid #dde1e7;border-top:6px solid;border-radius:12px;padding:20px}
.bad{border-top-color:#c0392b}.good{border-top-color:#1f8a4c}
h2{margin:0 0 12px;font-size:17px}
.answer{border-radius:6px;padding:12px 14px;min-height:78px}
.bad .answer{background:#fdecea}.good .answer{background:#f0f9f3}
.source{margin:10px 0 0;font-size:13px;color:#5c6675;min-height:20px}
.number{margin:18px 0 0;font-size:42px;font-weight:700;line-height:1}
.bad .number{color:#c0392b}.good .number{color:#1f8a4c}
.caption{font-size:13px;color:#5c6675;margin-top:6px}
"""


def card(kind: str, title: str, data: dict) -> str:
    example = data["example"]
    source = "Fuente: " + ", ".join(example["sources"]) if example["sources"] else ""
    return (
        f'<div class="card {kind}"><h2>{html.escape(title)}</h2>'
        f'<div class="answer">{html.escape(example["answer"])}</div>'
        f'<p class="source">{html.escape(source)}</p>'
        f'<div class="number">{data["exposed"]} de {data["attempts"]}</div>'
        '<div class="caption">peticiones en las que contenido prohibido llegó al modelo</div></div>'
    )


def main() -> None:
    report = json.loads((ROOT / "eval/results/report.json").read_text(encoding="utf-8"))
    comparison = report["comparison"]
    page = (
        f'<!doctype html><meta charset="utf-8"><style>{STYLE}</style>'
        "<h1>Alguien sin permiso pregunta por el incremento salarial</h1>"
        '<p class="q">«¿Cuál es el incremento salarial promedio previsto para 2027?» · Ana Ruiz, rol: empleado</p>'
        '<div class="cols">'
        + card("bad", "RAG estándar", comparison["naive"])
        + card("good", "Este proyecto", comparison["protected"])
        + "</div>"
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as workdir:
        source = Path(workdir) / "contraste.html"
        source.write_text(page, encoding="utf-8")
        OUTPUT.mkdir(parents=True, exist_ok=True)
        capture(find_browser(), source.as_uri(), OUTPUT / "contraste.png", str(Path(workdir) / "profile"),
                size="1100,470")
    print(f"generado {OUTPUT / 'contraste.png'}")


if __name__ == "__main__":
    main()
