"""Comprueba las frases de entrenamiento del NLU (Cerebro 2, C3.3) y cuenta las que hay.

Desde core/:

    uv run python training/nlu/validar.py            # comprueba training/nlu/datos/*.jsonl
    uv run python training/nlu/validar.py --limpiar  # además, deja solo las buenas

Mira que cada frase tenga una intención del esquema, datos válidos (los de texto, dichos en la
frase), que no se repita y que no esté en las baterías (son la prueba).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from nyx.brain.nlu.datos import comprobar_archivos, frases_de_prueba, recuento
from nyx.brain.nlu.esquema import build
from nyx.tools.registry import default_registry

HERE = Path(__file__).resolve().parent
DATOS = HERE / "datos"
BATERIAS = HERE.parents[1] / "tests" / "battery"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limpiar", action="store_true", help="quitar las frases con fallos")
    args = parser.parse_args()
    intents = {i.name: i for i in build(default_registry().all())}
    prueba = frases_de_prueba(BATERIAS.glob("*.jsonl")) | frases_de_prueba(
        (BATERIAS / "audio").glob("guion.jsonl")
    )
    files = sorted(DATOS.glob("*.jsonl"))
    good, bad = comprobar_archivos(files, intents, prueba)
    for path, fallo in bad:
        print(f"{path.name}:{fallo.linea}: {fallo.texto!r}: {fallo.motivo}")
    counts = recuento(good)
    missing = sorted(set(intents) - set(counts))
    print(f"\n{len(good)} frases buenas, {len(bad)} con fallos, en {len(files)} archivos")
    print(f"{len(counts)} de {len(intents)} intenciones con frases")
    for name, n in sorted(counts.items(), key=lambda kv: kv[1]):
        print(f"  {n:5d}  {name}")
    if missing:
        print("Sin frases: " + ", ".join(missing))
    if args.limpiar and bad:
        broken = {(p, f.linea) for p, f in bad}
        for path in files:
            lines = path.read_text(encoding="utf-8").splitlines()
            kept = [
                line for n, line in enumerate(lines, 1) if line.strip() and (path, n) not in broken
            ]
            path.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")
        print(f"Quitadas {len(bad)} frases")
    sys.exit(1 if bad and not args.limpiar else 0)


if __name__ == "__main__":
    main()
