"""Frases de entrenamiento del NLU (Cerebro 2, C3.3): formato y comprobación.

Una frase por línea (JSONL):

    {"texto": "oye, pausa el spotify", "intencion": "media_control.pause",
     "datos": {"source": "spotify"}, "fuente": "claude-t1"}

- `datos`: solo lo que se dice en la frase. Los de tipo `texto` se copian tal cual se dicen
  («el lol», no «League of Legends»): pasar de lo dicho al nombre del equipo es cosa del índice
  (C3.5), no del NLU.
- `fuente`: de dónde sale (plantilla, profesor, pasada por el oído…), para medir por separado.

Las baterías (`tests/battery/*.jsonl`) son la prueba: ninguna frase de entrenamiento puede
coincidir con una suya (`overlap`).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nyx.brain.nlu.esquema import Intent
from nyx.index.aliases import normalize

_SPACES = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s]")


def clave(texto: str) -> str:
    """Para comparar frases: minúsculas, sin tildes ni signos."""
    return _SPACES.sub(" ", _PUNCT.sub(" ", normalize(texto))).strip()


@dataclass(frozen=True, slots=True)
class Ejemplo:
    texto: str
    intencion: str
    datos: dict[str, Any]
    fuente: str = ""


@dataclass(frozen=True, slots=True)
class Fallo:
    linea: int
    texto: str
    motivo: str


def leer(path: Path) -> list[tuple[int, Ejemplo | str]]:
    """Las líneas de un archivo: el ejemplo o, si está mal formada, el motivo."""
    out: list[tuple[int, Ejemplo | str]] = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            out.append(
                (
                    n,
                    Ejemplo(
                        str(raw["texto"]),
                        str(raw["intencion"]),
                        dict(raw.get("datos") or {}),
                        str(raw.get("fuente", "")),
                    ),
                )
            )
        except (ValueError, KeyError, TypeError) as err:
            out.append((n, f"línea mal formada: {err}"))
    return out


def _check_value(intent: Intent, name: str, value: Any, texto: str) -> str | None:
    slot = next((s for s in intent.slots if s.name == name), None)
    if slot is None:
        return f"«{name}» no es un dato de {intent.name}"
    if slot.kind == "opcion":
        values = value if isinstance(value, list) else [value]
        bad = [v for v in values if str(v) not in slot.options]
        return f"«{name}»: {bad} no está en {list(slot.options)}" if bad else None
    if slot.kind == "numero":
        ok = isinstance(value, int | float) and not isinstance(value, bool)
        return None if ok else f"«{name}» tiene que ser un número"
    if slot.kind == "si_no":
        return None if isinstance(value, bool) else f"«{name}» tiene que ser true o false"
    if slot.kind == "formato":
        ok = isinstance(value, str) and re.fullmatch(slot.pattern, value) is not None
        return None if ok else f"«{name}»: {value!r} no tiene la forma {slot.pattern}"
    # texto: tiene que decirse en la frase
    values = value if isinstance(value, list) else [value]
    said = f" {clave(texto)} "
    missing = [v for v in values if not isinstance(v, str) or f" {clave(v)} " not in said]
    return f"«{name}»: {missing} no aparece en la frase" if missing else None


def comprobar(ejemplo: Ejemplo, intents: Mapping[str, Intent]) -> list[str]:
    """Lo que está mal en un ejemplo (vacía si está bien)."""
    intent = intents.get(ejemplo.intencion)
    if intent is None:
        return [f"intención desconocida «{ejemplo.intencion}»"]
    if not clave(ejemplo.texto):
        return ["frase vacía"]
    problems = [
        p
        for name, value in ejemplo.datos.items()
        if (p := _check_value(intent, name, value, ejemplo.texto)) is not None
    ]
    if intent.tool is None and ejemplo.datos:
        problems.append(f"{intent.name} no lleva datos")
    return problems


def comprobar_archivos(
    paths: Iterable[Path], intents: Mapping[str, Intent], prueba: set[str]
) -> tuple[list[Ejemplo], list[tuple[Path, Fallo]]]:
    """Los ejemplos buenos de todos los archivos y los fallos: mal formados, mal etiquetados,
    repetidos (entre todos los archivos) o iguales a una frase de las baterías (`prueba`)."""
    good: list[Ejemplo] = []
    bad: list[tuple[Path, Fallo]] = []
    seen: set[str] = set()
    for path in paths:
        for n, item in leer(path):
            if isinstance(item, str):
                bad.append((path, Fallo(n, "", item)))
                continue
            key = clave(item.texto)
            problems = comprobar(item, intents)
            if key in seen:
                problems.append("repetida")
            if key in prueba:
                problems.append("está en la batería (es de prueba, no de entrenamiento)")
            if problems:
                bad.append((path, Fallo(n, item.texto, "; ".join(problems))))
                continue
            seen.add(key)
            good.append(item)
    return good, bad


def frases_de_prueba(paths: Iterable[Path]) -> set[str]:
    """Las frases de las baterías, para que ninguna se cuele en el entrenamiento."""
    out: set[str] = set()
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.add(clave(str(json.loads(line).get("frase", ""))))
    out.discard("")
    return out


def recuento(ejemplos: Iterable[Ejemplo]) -> Counter[str]:
    return Counter(e.intencion for e in ejemplos)
