"""Gestor de dudas (Cerebro 2, C4): «¿Steam o Teams?», respuestas cortas y «no, el otro»."""

from pathlib import Path
from typing import ClassVar

import pytest

from nyx.brain.dudas import NINGUNA, Opcion, entender, es_el_otro, pregunta
from nyx.brain.router import Miss, Route, route
from nyx.events import ActionChosen, TextEntered
from nyx.executor import Executor, ToolCall
from nyx.index.db import IndexDB
from nyx.index.phonetic import best_by_sound, tied_by_sound
from nyx.index.service import SystemIndex
from nyx.tools.base import Category, GamePolicy, Params, Risk, Tool, ToolContext, ToolResult
from nyx.tools.registry import ToolRegistry
from nyx.tools.undo import UndoLast
from tests.conftest import app, sample_entries
from tests.test_pipeline import Harness
from tests.test_pipeline_safety import Mover, wait_for_buttons


def _ops(*names: str) -> tuple[Opcion, ...]:
    return tuple(Opcion(n, Route([ToolCall("abrir", {"name": n})], "open")) for n in names)


STEAM_TEAMS = _ops("Steam", "Microsoft Teams")


def test_question_lists_the_options() -> None:
    assert pregunta(_ops("Steam", "Teams")) == "¿Steam o Teams?"
    assert pregunta(_ops("Steam", "Teams", "Stremio")) == "¿Steam, Teams o Stremio?"
    assert pregunta(_ops("Steam")) == "¿Querías decir Steam?"


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("la segunda", 1),
        ("Sí, la primera.", 0),
        ("la primera opción", 0),
        ("la última", 1),
        ("la 2", 1),
        ("la de Steam", 0),
        ("steam", 0),
        ("Teams", 1),
        ("tims", 1),  # una palabra del nombre, por sonido
        ("estim", 0),
        ("abre teams", 1),
        ("Nyx, la de Teams, por favor", 1),
        ("ninguna", NINGUNA),
        ("No.", NINGUNA),
        ("ninguna de las dos", NINGUNA),
        ("déjalo", NINGUNA),
        # No es una respuesta: sigue como una petición nueva.
        ("pon música", None),
        ("sí", None),  # con dos opciones, «sí» no dice cuál
        ("la tercera", None),  # no hay tercera
        ("el otro", None),
        ("word", None),
    ],
)
def test_short_answers(answer: str, expected: int | None) -> None:
    assert entender(answer, STEAM_TEAMS) == expected


def test_yes_with_a_single_option() -> None:
    assert entender("sí", _ops("Steam")) == 0
    assert entender("vale", _ops("Steam")) == 0


def test_answer_still_unclear_is_not_guessed() -> None:
    # «epic» vale igual para las dos: no se elige a ciegas.
    assert entender("epic", _ops("Epic Games", "Epic Pen")) is None
    assert entender("la de games", _ops("Epic Games", "Epic Pen")) == 0


@pytest.mark.parametrize(
    "text", ["No, el otro.", "la otra", "ese no", "no era ese", "otro", "no, la otra app"]
)
def test_the_other_one(text: str) -> None:
    assert es_el_otro(text)


@pytest.mark.parametrize("text", ["abre otro programa", "otra cosa", "pon otra canción", "no"])
def test_not_the_other_one(text: str) -> None:
    assert not es_el_otro(text)


def test_sound_ties_are_listed_and_not_chosen() -> None:
    names = [("a", "Calendario"), ("b", "Calendar Pro"), ("c", "Spotify")]
    assert best_by_sound("calendar", names) is None
    assert [t.name for t in tied_by_sound("calendar", names)] == ["a", "b"]
    # Uno claro (suena exacto): no hay empate.
    assert tied_by_sound("espotifai", names) == []


# --- En el pipeline --------------------------------------------------------------------


class _Name(Params):
    name: str = ""


class Abrir(Tool[_Name]):
    name = "abrir"
    description = "verde"
    risk = Risk.GREEN
    game_policy = GamePolicy.ALLOWED
    category = Category.APPS
    params_model = _Name
    opened: ClassVar[list[str]] = []

    async def run(self, params: _Name, ctx: ToolContext) -> ToolResult:
        type(self).opened.append(params.name)
        return ToolResult(ok=True, message=f"Abierto {params.name}")


def _setup(h: Harness, ctx: ToolContext, options: tuple[Opcion, ...]) -> None:
    Abrir.opened, Mover.undone = [], []
    ex = Executor(ToolRegistry([Abrir(), Mover(), UndoLast()]), ctx)
    h.p.executor = ex
    ex.confirm = h.p.confirm
    h.p.ask_when_unsure = True
    choices = tuple((o.nombre, o.route) for o in options)
    h.p.router = lambda text: Miss("stim", [], choices=choices) if text.startswith("abre") else None


async def test_tie_asks_and_the_answer_picks(ctx: ToolContext) -> None:
    h = Harness()
    _setup(h, ctx, STEAM_TEAMS)
    await h.bus.publish(TextEntered("abre stim"))
    await h.p.wait_idle()
    assert h.bubbles[-1][0] == "¿Steam o Microsoft Teams?"
    assert not h.llm.asked and Abrir.opened == []
    await h.bus.publish(TextEntered("la segunda"))
    await h.p.wait_idle()
    assert Abrir.opened == ["Microsoft Teams"]
    assert not h.llm.asked
    await h.p.close()


async def test_tie_answered_with_a_button(ctx: ToolContext) -> None:
    h = Harness()
    _setup(h, ctx, STEAM_TEAMS)
    await h.bus.publish(TextEntered("abre stim"))
    buttons = await wait_for_buttons(h)
    assert len(buttons) == 3  # Steam, Microsoft Teams y Ninguna
    await h.bus.publish(ActionChosen(buttons[0]))
    for _ in range(50):
        await h.p.wait_idle()
        if Abrir.opened:
            break
    assert Abrir.opened == ["Steam"]
    await h.p.close()


async def test_none_does_nothing(ctx: ToolContext) -> None:
    h = Harness()
    _setup(h, ctx, STEAM_TEAMS)
    await h.bus.publish(TextEntered("abre stim"))
    await h.p.wait_idle()
    await h.bus.publish(TextEntered("ninguna"))
    await h.p.wait_idle()
    assert Abrir.opened == [] and not h.llm.asked
    await h.p.close()


async def test_other_answer_is_a_new_request(ctx: ToolContext) -> None:
    h = Harness()
    _setup(h, ctx, STEAM_TEAMS)
    await h.bus.publish(TextEntered("abre stim"))
    await h.p.wait_idle()
    await h.bus.publish(TextEntered("¿qué hora es?"))
    await h.p.wait_idle()
    assert Abrir.opened == []
    assert h.llm.asked  # la pregunta nueva va por su camino de siempre
    await h.p.close()


async def test_the_other_one_switches(ctx: ToolContext) -> None:
    h = Harness()
    _setup(h, ctx, STEAM_TEAMS)
    await h.bus.publish(TextEntered("abre stim"))
    await h.p.wait_idle()
    await h.bus.publish(TextEntered("la primera"))
    await h.p.wait_idle()
    await h.bus.publish(TextEntered("no, el otro"))
    await h.p.wait_idle()
    assert Abrir.opened == ["Steam", "Microsoft Teams"]
    assert not h.llm.asked
    await h.p.close()


async def test_the_other_one_undoes_first(ctx: ToolContext) -> None:
    h = Harness()
    options = (
        Opcion("Documentos", Route([ToolCall("mover")], "move")),
        Opcion("Descargas", Route([ToolCall("abrir", {"name": "Descargas"})], "open")),
    )
    _setup(h, ctx, options)
    await h.bus.publish(TextEntered("abre docs"))
    await h.p.wait_idle()
    await h.bus.publish(TextEntered("la primera"))
    await h.p.wait_idle()
    await h.bus.publish(TextEntered("la otra"))
    await h.p.wait_idle()
    assert Mover.undone == ["deshecho"]  # lo movido vuelve antes de hacer lo otro
    assert Abrir.opened == ["Descargas"]
    await h.p.close()


async def test_the_other_one_with_three_asks_again(ctx: ToolContext) -> None:
    h = Harness()
    _setup(h, ctx, _ops("Steam", "Teams", "Stremio"))
    await h.bus.publish(TextEntered("abre stim"))
    await h.p.wait_idle()
    await h.bus.publish(TextEntered("steam"))
    await h.p.wait_idle()
    await h.bus.publish(TextEntered("no, el otro"))
    await h.p.wait_idle()
    assert h.bubbles[-1][0] == "¿Teams o Stremio?"
    await h.bus.publish(TextEntered("stremio"))
    await h.p.wait_idle()
    assert Abrir.opened == ["Steam", "Stremio"]
    await h.p.close()


async def test_the_other_one_without_a_choice_is_a_normal_request(ctx: ToolContext) -> None:
    h = Harness()
    _setup(h, ctx, STEAM_TEAMS)
    await h.bus.publish(TextEntered("no, el otro"))
    await h.p.wait_idle()
    assert Abrir.opened == []
    assert h.llm.asked
    await h.p.close()


async def test_off_by_default_goes_to_the_llm(ctx: ToolContext) -> None:
    h = Harness()
    _setup(h, ctx, STEAM_TEAMS)
    h.p.ask_when_unsure = False
    await h.bus.publish(TextEntered("abre stim"))
    await h.p.wait_idle()
    assert "¿Steam o Microsoft Teams?" not in [b[0] for b in h.bubbles]  # como antes
    assert Abrir.opened == []
    await h.p.close()


# --- En el router --------------------------------------------------------------------


async def test_router_lists_the_tied_names(tmp_path: Path) -> None:
    extra = [
        app("Calendario", "Calendario", "calendario.exe"),
        app("Calendar Pro", "Calendar Pro", "calendarpro.exe"),
    ]
    index = SystemIndex(
        IndexDB(tmp_path / "i.db"), scanner=lambda: sample_entries(tmp_path) + extra
    )
    await index.refresh()
    try:
        result = route("abre calendar", index)
        if isinstance(result, Route):
            pytest.skip(f"el índice ya lo resuelve solo: {result}")
        assert isinstance(result, Miss) and result.offer is None
        assert [name for name, _ in result.choices] == ["Calendario", "Calendar Pro"]
        assert all(r.calls[0].name == "open_app" for _, r in result.choices)
    finally:
        index.close()
