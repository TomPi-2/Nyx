"""Esquema de intenciones del NLU (Cerebro 2, C3.1), sacado del registro de herramientas.

Cada herramienta es una intención; si tiene un dato `action` con opciones fijas, cada opción es
una intención aparte («media_control.pause», «media_control.next»), porque se dicen de formas
muy distintas. Los demás datos son las casillas que el NLU rellena:

- `texto`: se copia tal cual de la frase (una app, una carpeta, lo que hay que escribir).
- `opcion`: una de una lista fija (`hoy`/`mañana`, `monitor`/`ventana`…).
- `numero` y `si_no`: se sacan de la frase y se convierten.
- `formato`: texto con forma fija (hora «HH:MM», fecha «AAAA-MM-DD»); el NLU marca el trozo y
  un conversor lo pasa a esa forma.

Además hay tres intenciones que no son herramientas: `conversacion` (preguntas y charla, para
el LLM), `no_para_nyx` (habla con otra persona o piensa en voz alta) y `fuera_de_dominio`
(pide algo que Nyx no tiene).

El esquema se guarda en `training/nlu/intenciones.json` (`uv run python
training/nlu/esquema.py`) y una prueba avisa si se queda atrás del registro.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from nyx.executor import ToolCall
from nyx.tools.app_catalog import ALL_ACTIONS
from nyx.tools.base import Tool

SlotKind = Literal["texto", "opcion", "numero", "si_no", "formato"]

#: Intenciones que no son herramientas.
CONVERSACION = "conversacion"
NO_PARA_NYX = "no_para_nyx"
FUERA_DE_DOMINIO = "fuera_de_dominio"
EXTRA: dict[str, str] = {
    CONVERSACION: "Preguntas, charla o lo que necesita pensar: lo contesta el LLM.",
    NO_PARA_NYX: "No va para Nyx: habla con otra persona, piensa en voz alta, lee algo.",
    FUERA_DE_DOMINIO: "Pide algo que Nyx no tiene ni puede hacer (pedir comida, llamar…).",
}

#: Dato que parte una herramienta en varias intenciones.
ACTION = "action"
_EXAMPLES = re.compile(r"«([^»]+)»")
#: Herramientas cuyo `action` es texto libre en el esquema pero tiene una lista cerrada.
_ACTIONS: dict[str, tuple[str, ...]] = {"app_action": tuple(ALL_ACTIONS)}
#: Datos de texto que no se copian de la frase sino que se escriben con una forma fija
#: («control s» → «ctrl+s»).
_FORMATS: dict[tuple[str, str], str] = {("send_hotkey", "keys"): r"^[a-z0-9]+(?:\+[a-z0-9]+)*$"}


@dataclass(frozen=True, slots=True)
class Slot:
    name: str
    kind: SlotKind
    description: str = ""
    options: tuple[str, ...] = ()
    pattern: str = ""
    required: bool = False

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"nombre": self.name, "tipo": self.kind}
        if self.description:
            out["descripcion"] = self.description
        if self.options:
            out["opciones"] = list(self.options)
        if self.pattern:
            out["patron"] = self.pattern
        if self.required:
            out["obligatorio"] = True
        return out


@dataclass(frozen=True, slots=True)
class Intent:
    name: str  # «open_app», «media_control.pause», «conversacion»
    tool: str | None  # None en las que no son herramientas
    action: str | None
    description: str
    risk: str | None = None
    in_game: str | None = None
    slots: tuple[Slot, ...] = ()
    examples: tuple[str, ...] = field(default=())

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"intencion": self.name, "descripcion": self.description}
        if self.tool is not None:
            out["herramienta"] = self.tool
            if self.action is not None:
                out["accion"] = self.action
            out["riesgo"] = self.risk
            out["en_partida"] = self.in_game
        out["datos"] = [s.as_dict() for s in self.slots]
        if self.examples:
            out["ejemplos"] = list(self.examples)
        return out


def _plain(prop: Mapping[str, Any]) -> Mapping[str, Any]:
    """El tipo de verdad de un dato opcional (`anyOf: [X, null]` → X)."""
    if "anyOf" in prop:
        for option in prop["anyOf"]:
            if option.get("type") != "null":
                return {**prop, **option}
    return prop


def _slot(name: str, prop: Mapping[str, Any], required: bool) -> Slot:
    plain = _plain(prop)
    description = str(prop.get("description", ""))
    if "enum" in plain:
        options = tuple(str(v) for v in plain["enum"])
        return Slot(name, "opcion", description, options, required=required)
    kind = plain.get("type")
    if kind == "integer" or kind == "number":
        return Slot(name, "numero", description, required=required)
    if kind == "boolean":
        return Slot(name, "si_no", description, required=required)
    if kind == "array":
        items = plain.get("items", {})
        if "enum" in items:
            options = tuple(str(v) for v in items["enum"])
            return Slot(name, "opcion", description, options, required=required)
        return Slot(name, "texto", description, required=required)
    if "pattern" in plain:
        return Slot(name, "formato", description, pattern=str(plain["pattern"]), required=required)
    return Slot(name, "texto", description, required=required)


def intents_for(tool: Tool[Any]) -> list[Intent]:
    """Las intenciones de una herramienta (una por acción si tiene `action` con opciones)."""
    schema = tool.params_model.model_json_schema()
    props: dict[str, Any] = schema.get("properties", {})
    required = set(schema.get("required", []))
    slots = tuple(
        Slot(n, "formato", str(p.get("description", "")), pattern=fmt, required=n in required)
        if (fmt := _FORMATS.get((tool.name, n)))
        else _slot(n, p, n in required)
        for n, p in props.items()
        if n != ACTION
    )
    description = tool.description.strip()
    examples = tuple(_EXAMPLES.findall(description))
    risk, in_game = str(tool.risk), str(tool.game_policy)
    action = props.get(ACTION)
    options = _plain(action).get("enum") if action is not None else None
    options = options or _ACTIONS.get(tool.name)
    if not options:
        return [Intent(tool.name, tool.name, None, description, risk, in_game, slots, examples)]
    return [
        Intent(f"{tool.name}.{value}", tool.name, str(value), description, risk, in_game, slots)
        for value in options
    ]


def build(tools: Iterable[Tool[Any]]) -> list[Intent]:
    """Todas las intenciones: las de las herramientas que ve el LLM y las tres de fuera."""
    out: list[Intent] = []
    for tool in sorted(tools, key=lambda t: t.name):
        if tool.llm_visible and tool.name != "undo":  # «deshaz» lo resuelven las reglas
            out.extend(intents_for(tool))
    out.extend(Intent(name, None, None, text) for name, text in EXTRA.items())
    return out


def as_json(intents: Iterable[Intent]) -> dict[str, Any]:
    return {"version": 1, "intenciones": [i.as_dict() for i in intents]}


def render(tools: Iterable[Tool[Any]]) -> str:
    """El contenido de `training/nlu/intenciones.json`."""
    return json.dumps(as_json(build(tools)), ensure_ascii=False, indent=2) + "\n"


def intent_name(tool: str, arguments: Mapping[str, Any], intents: Mapping[str, Intent]) -> str:
    """La intención de una llamada (`media_control` con action=pause → «media_control.pause»)."""
    action = arguments.get(ACTION)
    if action is not None and f"{tool}.{action}" in intents:
        return f"{tool}.{action}"
    return tool


def to_call(intent: Intent, values: Mapping[str, Any]) -> ToolCall | None:
    """La llamada a la herramienta para una intención con sus datos (None si no es una)."""
    if intent.tool is None:
        return None
    arguments = {k: v for k, v in values.items() if k != ACTION}
    if intent.action is not None:
        arguments = {ACTION: intent.action, **arguments}
    return ToolCall(intent.tool, arguments)
