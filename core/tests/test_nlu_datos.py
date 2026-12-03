"""NLU (Cerebro 2, C3): esquema de intenciones y comprobación de las frases de entrenamiento."""

import json
from pathlib import Path

from nyx.brain.nlu.datos import Ejemplo, clave, comprobar, comprobar_archivos, frases_de_prueba
from nyx.brain.nlu.esquema import (
    CONVERSACION,
    FUERA_DE_DOMINIO,
    NO_PARA_NYX,
    build,
    intent_name,
    render,
    to_call,
)
from nyx.tools.registry import default_registry

CORE = Path(__file__).resolve().parents[1]
NLU = CORE / "training" / "nlu"
INTENTS = {i.name: i for i in build(default_registry().all())}


def test_schema_file_is_up_to_date() -> None:
    saved = json.loads((NLU / "intenciones.json").read_text(encoding="utf-8"))
    assert saved == json.loads(render(default_registry().all())), (
        "El esquema del NLU se ha quedado atrás de las herramientas: "
        "uv run python training/nlu/esquema.py"
    )


def test_actions_are_split_into_intents() -> None:
    assert "media_control.pause" in INTENTS and "media_control" not in INTENTS
    assert "app_action.zoom_in" in INTENTS  # su `action` es texto, pero con lista cerrada
    assert "open_app" in INTENTS
    assert {CONVERSACION, NO_PARA_NYX, FUERA_DE_DOMINIO} <= set(INTENTS)
    assert "undo" not in INTENTS  # lo resuelven las reglas
    pause = INTENTS["media_control.pause"]
    assert "action" not in {s.name for s in pause.slots}
    assert {s.name: s.kind for s in pause.slots}["music"] == "si_no"


def test_slot_kinds() -> None:
    alarm = {s.name: s for s in INTENTS["set_alarm"].slots}
    assert alarm["time"].kind == "formato"
    assert alarm["day"].kind == "opcion" and "tomorrow" in alarm["day"].options
    volume = {s.name: s.kind for s in INTENTS["set_volume"].slots}
    assert volume == {"level": "numero", "change": "numero", "mute": "si_no", "app": "texto"}


def test_intent_to_call_and_back() -> None:
    call = to_call(INTENTS["media_control.next"], {"source": "spotify"})
    assert call is not None
    assert (call.name, call.arguments) == ("media_control", {"action": "next", "source": "spotify"})
    assert intent_name(call.name, call.arguments, INTENTS) == "media_control.next"
    assert intent_name("open_app", {"name": "Spotify"}, INTENTS) == "open_app"
    assert to_call(INTENTS[CONVERSACION], {}) is None


def test_good_example() -> None:
    ok = Ejemplo("oye, ¿me pones el Spotify al 30?", "set_volume", {"level": 30, "app": "Spotify"})
    assert comprobar(ok, INTENTS) == []
    alarm = Ejemplo("despiértame mañana a las 7", "set_alarm", {"time": "07:00", "day": "tomorrow"})
    assert comprobar(alarm, INTENTS) == []


def test_bad_examples() -> None:
    def problems(texto: str, intent: str, datos: dict[str, object]) -> list[str]:
        return comprobar(Ejemplo(texto, intent, dict(datos)), INTENTS)

    assert problems("abre el lol", "open_app", {"name": "League of Legends"})  # no se dice así
    assert problems("abre steam", "abrir_app", {})  # intención desconocida
    assert problems("pon una alarma", "set_alarm", {"day": "pasado"})  # opción que no existe
    assert problems("pon una alarma a las 7", "set_alarm", {"time": "7"})  # no es HH:MM
    assert problems("sube el volumen", "set_volume", {"level": "alto"})  # no es un número
    assert problems("¿qué tal?", CONVERSACION, {"name": "x"})  # no lleva datos
    assert problems("abre steam", "open_app", {"nombre": "steam"})  # dato que no existe


def test_files_reject_repeats_and_test_phrases(tmp_path: Path) -> None:
    battery = tmp_path / "bateria.jsonl"
    battery.write_text(json.dumps({"frase": "Abre Spotify"}) + "\n", encoding="utf-8")
    data = tmp_path / "datos.jsonl"
    rows = [
        {"texto": "abre spotify", "intencion": "open_app", "datos": {"name": "spotify"}},
        {"texto": "ábreme el Discord", "intencion": "open_app", "datos": {"name": "Discord"}},
        {"texto": "Ábreme el discord.", "intencion": "open_app", "datos": {"name": "discord"}},
    ]
    data.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\nno es json\n",
        encoding="utf-8",
    )
    good, bad = comprobar_archivos([data], INTENTS, frases_de_prueba([battery]))
    assert [e.texto for e in good] == ["ábreme el Discord"]
    reasons = [f.motivo for _, f in bad]
    assert any("batería" in r for r in reasons)
    assert any("repetida" in r for r in reasons)
    assert any("mal formada" in r for r in reasons)


def test_key_ignores_case_accents_and_signs() -> None:
    assert clave("¿Ábreme   el Discord?") == clave("abreme el discord")


def test_training_data_is_valid() -> None:
    """Las frases que ya hay en training/nlu/datos/ están bien (o no hay ninguna)."""
    battery = CORE / "tests" / "battery"
    prueba = frases_de_prueba([*battery.glob("*.jsonl"), battery / "audio" / "guion.jsonl"])
    _, bad = comprobar_archivos(sorted((NLU / "datos").glob("*.jsonl")), INTENTS, prueba)
    assert bad == [], f"{len(bad)} frases con fallos: uv run python training/nlu/validar.py"
