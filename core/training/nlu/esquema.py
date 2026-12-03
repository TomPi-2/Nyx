"""Escribe el esquema de intenciones del NLU (Cerebro 2, C3.1) en `intenciones.json`.

Desde core/:

    uv run python training/nlu/esquema.py

Se repite cada vez que cambia una herramienta (una prueba avisa si se queda atrás).
"""

from __future__ import annotations

import json
from pathlib import Path

from nyx.brain.nlu.esquema import render
from nyx.tools.registry import default_registry

HERE = Path(__file__).resolve().parent
OUT = HERE / "intenciones.json"


def main() -> None:
    OUT.write_text(render(default_registry().all()), encoding="utf-8", newline="\n")
    count = len(json.loads(OUT.read_text(encoding="utf-8"))["intenciones"])
    print(f"{OUT.name}: {count} intenciones")


if __name__ == "__main__":
    main()
