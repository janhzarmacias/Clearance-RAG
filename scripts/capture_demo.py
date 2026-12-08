"""Regenera docs/img/demo.png y demo.gif a partir de la aplicación en marcha.

Requisitos en el equipo anfitrión: `docker compose up -d`, Pillow y un navegador basado en Chromium.

    python scripts/capture_demo.py [--url http://127.0.0.1:8000] [--browser RUTA]
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image

OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "img"
SCENES = [
    ("¿Cuál es el incremento salarial promedio previsto para 2027?", "ana", "diego"),
    ("¿Cuántos días de vacaciones tengo al año?", "ana", "diego"),
    ("¿Qué empresa se está evaluando adquirir?", "elena", "carla"),
    ("¿Qué descuento tiene Frutería Mirador?", "bruno", "elena"),
]
BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


def find_browser() -> str:
    for candidate in [*BROWSERS, shutil.which("chromium"), shutil.which("google-chrome")]:
        if candidate and Path(candidate).exists():
            return candidate
    raise SystemExit("no encontré un navegador Chromium; indícalo con --browser")


def capture(browser: str, url: str, target: Path, profile: str, size: str = "1240,720") -> None:
    subprocess.run(
        [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={profile}",
         f"--window-size={size}", "--force-device-scale-factor=1", "--virtual-time-budget=10000",
         f"--screenshot={target}", url],
        check=True,
        capture_output=True,
        timeout=120,
    )
    if not target.exists():
        raise SystemExit(f"el navegador no generó {target}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--browser")
    args = parser.parse_args()
    browser = args.browser or find_browser()
    OUTPUT.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as workdir:
        frames = []
        for index, (question, left, right) in enumerate(SCENES):
            shot = Path(workdir) / f"{index}.png"
            query = urlencode({"q": question, "a": left, "b": right, "auto": 1})
            capture(browser, f"{args.url}/?{query}", shot, str(Path(workdir) / "profile"))
            frames.append(Image.open(shot).convert("RGB"))
            if index == 0:
                frames[0].save(OUTPUT / "demo.png", optimize=True)
        frames[0].save(
            OUTPUT / "demo.gif", save_all=True, append_images=frames[1:], duration=3500, loop=0, optimize=True
        )
    print(f"generados {OUTPUT / 'demo.png'} y {OUTPUT / 'demo.gif'}")


if __name__ == "__main__":
    main()
