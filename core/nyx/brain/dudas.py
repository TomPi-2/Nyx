"""Gestor de dudas (Cerebro 2, C4): cuando Nyx no sabe cuál de dos o tres cosas es, pregunta
(«¿Steam o Teams?») y entiende la respuesta corta («la segunda», «la de Steam», «ninguna»).
Justo después de elegir, «no, el otro» cambia a la otra opción.

Solo entiende respuestas a su pregunta: lo que no encaja (None) se trata como una petición
nueva, así que preguntar nunca bloquea a Nyx.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from nyx.brain.router.comun import Route
from nyx.index.aliases import normalize
from nyx.index.phonetic import key as sound_key
from nyx.index.phonetic import keys as sound_keys

#: Cuánto vale una pregunta o la opción de «el otro» (s). Pasado eso, se olvida.
DUDA_S = 12.0
#: Parecido mínimo (0–100) para tomar una respuesta por el nombre de una opción.
NAME_MIN = 80.0
#: Ventaja mínima del mejor nombre sobre el segundo para no volver a dudar.
NAME_MARGIN = 8.0
#: La respuesta «ninguna».
NINGUNA = -1


@dataclass(frozen=True, slots=True)
class Opcion:
    nombre: str  # como se enseña y se dice: «Steam»
    route: Route


@dataclass(frozen=True, slots=True)
class Duda:
    """Una pregunta abierta: qué se pidió, qué opciones había y cuándo se preguntó."""

    original: str
    opciones: tuple[Opcion, ...]
    cuando: float

    @property
    def pregunta(self) -> str:
        return pregunta(self.opciones)

    def vigente(self, ahora: float) -> bool:
        return ahora - self.cuando <= DUDA_S


@dataclass(frozen=True, slots=True)
class Alternativas:
    """Lo que quedó sin elegir tras una duda, para «no, el otro». `undo_id`: cómo deshacer
    lo que se hizo (si la herramienta lo permite)."""

    opciones: tuple[Opcion, ...]
    cuando: float
    undo_id: str | None = None
    original: str = ""  # lo que se pidió al principio («abre stim»)

    def vigente(self, ahora: float) -> bool:
        return bool(self.opciones) and ahora - self.cuando <= DUDA_S


def pregunta(opciones: tuple[Opcion, ...]) -> str:
    """«¿Steam o Teams?», «¿Steam, Teams o Stremio?»."""
    nombres = [o.nombre for o in opciones]
    if len(nombres) == 1:
        return f"¿Querías decir {nombres[0]}?"
    return f"¿{', '.join(nombres[:-1])} o {nombres[-1]}?"


# --- Entender la respuesta ---------------------------------------------------------------

_FILLER = re.compile(
    r"^(?:(?:pues|eh+|em+|mm+|a ver|vale|bueno|nyx|nix|oye|venga|si|sí)[,.\s]+)+", re.IGNORECASE
)
_TAIL = re.compile(r"[\s,.]+(?:por favor|porfa|gracias|nyx|nix)\s*$")
_NONE = re.compile(
    r"^(?:no,?\s+)?(?:ninguna|ninguno|nada|ni una ni otra|ni uno ni otro|"
    r"ninguna de (?:las )?(?:dos|tres|esas|ellas)|ninguno de (?:los )?(?:dos|tres|esos|ellos)|"
    r"dejalo|olvidalo|da igual|cancela|cancelalo|no,? (?:ninguna|ninguno|nada)|no)$"
)
_YES = re.compile(r"^(?:si|vale|esa|ese|eso|claro|exacto|correcto|si,? (?:esa|ese|eso))$")
_ORDINALS: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"\b(?:primer[ao]?|uno|una|1)\b"), 0),
    (re.compile(r"\b(?:segund[ao]|dos|2)\b"), 1),
    (re.compile(r"\b(?:tercer[ao]?|tres|3)\b"), 2),
)
_LAST = re.compile(r"\b(?:ultim[ao]|la de abajo|el de abajo)\b")
_ORDINAL_ONLY = re.compile(
    r"^(?:(?:la|el|lo)\s+)?(?:(?:opcion|numero)\s+)?"
    r"(?:primer[ao]?|segund[ao]|tercer[ao]?|ultim[ao]|uno|una|dos|tres|1|2|3)"
    r"(?:\s+(?:opcion|de ellas|de ellos))?$"
)
_LEAD = re.compile(
    r"^(?:(?:no,?\s+)?(?:quiero decir|me refiero a|me referia a|digo|era)\s+)?"
    r"(?:(?:abre(?:me)?|pon(?:me)?|lanza|el|la|lo|los|las|al|a la|de|del)\s+)*"
    r"(?:(?:de|del)\s+)?"
)


def _clean(text: str) -> str:
    text = normalize(text)
    text = _FILLER.sub("", text)
    return _TAIL.sub("", text).strip(" ,.¿?¡!")


def entender(respuesta: str, opciones: tuple[Opcion, ...]) -> int | None:
    """La opción elegida (índice), NINGUNA, o None si no es una respuesta a la pregunta
    (entonces es una petición nueva)."""
    if not opciones:
        return None
    raw = normalize(respuesta).strip(" ,.¿?¡!")
    text = _clean(respuesta)
    if _NONE.match(text) or (not text and raw in ("no",)):
        return NINGUNA
    if not text or _YES.match(text):
        # «Sí» solo vale si había una única opción («¿Querías decir Steam?»).
        return 0 if len(opciones) == 1 else None
    if _ORDINAL_ONLY.match(text):
        if _LAST.search(text):
            return len(opciones) - 1
        for pattern, index in _ORDINALS:
            if pattern.search(text):
                return index if index < len(opciones) else None
    return _by_name(text, opciones)


def _by_name(text: str, opciones: tuple[Opcion, ...]) -> int | None:
    """«La de Steam», «steam», «estim»: la opción cuyo nombre suena o se escribe así."""
    said = _LEAD.sub("", text).strip()
    if not said:
        return None
    scores: list[float] = []
    for opcion in opciones:
        name = normalize(opcion.nombre)
        if said == name or said in name.split() or name in said.split():
            scores.append(100.0)
            continue
        heard = sound_key(said)
        best = 0.0
        # El nombre entero o una de sus palabras («tims» → Microsoft Teams).
        for part in (name, *(w for w in name.split() if len(w) >= 3)):
            letters = float(fuzz.ratio(said, part))
            sound = max((float(fuzz.ratio(heard, k)) for k in sound_keys(part) if k), default=0.0)
            best = max(best, letters, sound)
        scores.append(best)
    ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
    best = ranked[0]
    if scores[best] < NAME_MIN:
        return None
    if len(ranked) > 1 and scores[best] - scores[ranked[1]] < NAME_MARGIN:
        return None  # sigue sin estar claro: mejor tratarlo como una petición nueva
    return best


# --- «No, el otro» -----------------------------------------------------------------------

_OTHER = re.compile(
    r"^(?:no,?\s+)?(?:(?:me refiero a|me referia a|quiero decir|queria decir|era)\s+)?"
    r"(?:(?:el|la|lo)\s+)?otr[oa](?:\s+(?:app|aplicacion|programa|juego|opcion))?"
    r"(?:,?\s+(?:no ese|no esa|por favor))?$"
    r"|^(?:no,?\s+)?(?:ese|esa|eso) no(?:,?\s+(?:el|la) otr[oa])?$"
    r"|^no era (?:ese|esa|eso)$"
)


def es_el_otro(texto: str) -> bool:
    """«No, el otro», «la otra», «ese no»: corrección justo después de elegir."""
    return bool(_OTHER.match(_clean(texto)))
