# Datos del NLU (plan «Cerebro 2», C3)

El NLU es el router nuevo: un codificador pequeño en la CPU que dice la **intención** de una
frase y marca sus **datos** (app, número, hora…). Esta carpeta tiene su esquema y sus frases de
entrenamiento. El modelo y su entrenamiento llegan después (C3.2), en el PC.

| Archivo | Qué es |
| --- | --- |
| `intenciones.json` | El esquema: una intención por herramienta (o por acción) y tres de fuera. Lo escribe `esquema.py`. |
| `datos/*.jsonl` | Frases de entrenamiento, una por línea. |
| `esquema.py` | Regenera `intenciones.json` desde el registro de herramientas. |
| `validar.py` | Comprueba las frases y cuenta cuántas hay por intención. |

Desde `core/`:

```powershell
uv run python training/nlu/esquema.py             # tras cambiar una herramienta
uv run python training/nlu/validar.py             # comprobar las frases
uv run python training/nlu/validar.py --limpiar   # y quitar las que fallan
```

## Formato de una frase

```json
{"texto": "oye, pausa el spotify", "intencion": "media_control.pause", "datos": {"source": "spotify"}, "fuente": "claude-t1"}
```

- `intencion`: una de `intenciones.json`. Las herramientas con `action` se parten en una
  intención por acción (`media_control.pause`); `action` no va en `datos`.
- `datos`: solo los que se dicen en la frase, con su nombre del esquema.
  - `texto`: tal cual se dice en la frase («el lol» → `"lol"`, nunca «League of Legends»:
    pasar de lo dicho al nombre del equipo es cosa del índice).
  - `opcion`: uno de los códigos de `opciones` (`"tomorrow"`, no «mañana»).
  - `numero`: un número (`30`), `si_no`: `true`/`false`.
  - `formato`: con su forma (`"07:30"` para la hora, `"2026-12-24"` para la fecha).
- `fuente`: de dónde sale (`claude-t1` = primera tanda escrita por Claude como profesor).
- Intenciones sin herramienta: `conversacion` (preguntas y charla: el LLM), `no_para_nyx`
  (habla con otra persona, piensa en voz alta) y `fuera_de_dominio` (pide algo que Nyx no
  tiene). No llevan datos.

## Reglas

- Las baterías (`tests/battery/*.jsonl` y el guion de audio) son la prueba: ninguna de sus
  frases puede estar aquí (`validar.py` lo comprueba, y también una prueba de pytest).
- Nada de rutas ni datos personales reales.
- Las tandas siguientes (C3.3): plantillas × nombres del equipo, paráfrasis del profesor en
  local y **pasadas por el oído** (frase → voz sintética → ruido → Whisper) para que el NLU
  aprenda lo que Whisper transcribe de verdad.
