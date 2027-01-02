"""WLED strips (ADR-0038): one controller is one appliance.

The `wled` integration gives a light per segment, a main light once there are
several, and hides the palette and the speed in `select` and `number` entities
of their own. Here they become one light with `strip`. The entities are found
by unique id, which does not depend on the language or on renaming:
`{mac}` the main light, `{mac}_{n}` a segment, `{mac}_palette_{n}`,
`{mac}_speed_{n}` and `{mac}_audio_reactive`.

The palette, the speed and the microphone are settings of a light the user
exposed, so they are read and changed although not exposed themselves. A
segment whose light is not exposed is neither shown nor touched. The main light
acts on every segment, so it is used only when it is exposed itself or when all
the segments are.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import re
from typing import Any

from homeassistant.components.light import DATA_COMPONENT
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

WLED_PLATFORM = "wled"
# Places of effects that were removed from the firmware.
RESERVED = "RSVD"
_SEGMENT_ID = re.compile(r"(?P<mac>[0-9a-fA-F]+)_(?P<segment>\d+)")
_SET_KEYS = ("effect", "palette", "speed", "rgb_color", "audio")


class InvalidStripData(Exception):
    """The command does not fit this strip; nothing was changed."""


class MainNotExposed(Exception):
    """The controller is off, and its main light is not ours to turn on."""


@dataclass(frozen=True)
class Segment:
    id: int
    light: str
    palette: str | None
    speed: str | None


@dataclass(frozen=True)
class Strip:
    """The entities of one controller; `lights` are all of it that is exposed."""

    device_id: str
    main: str | None
    audio: str | None
    segments: tuple[Segment, ...]
    lights: tuple[str, ...]
    main_allowed: bool

    @property
    def entity_id(self) -> str:
        """The light that stands for the whole strip."""
        return self.segments[0].light

    @property
    def members(self) -> set[str]:
        """Every entity a change of which may change the strip."""
        found = {self.main, self.audio, *self.lights}
        for segment in self.segments:
            found |= {segment.light, segment.palette, segment.speed}
        return {entity_id for entity_id in found if entity_id}


def find_strip(hass: HomeAssistant, entity_id: str, exposed: Callable[[str], bool]) -> Strip | None:
    """The strip this light belongs to; None for any other light, and for a
    controller with no segment exposed (its main light is then a plain one)."""
    entities = er.async_get(hass)
    entry = entities.async_get(entity_id)
    if entry is None or entry.platform != WLED_PLATFORM or not entry.device_id or not entity_id.startswith("light."):
        return None
    entries = {
        (e.entity_id.split(".")[0], str(e.unique_id)): e
        for e in er.async_entries_for_device(entities, entry.device_id, include_disabled_entities=False)
        if e.platform == WLED_PLATFORM
    }

    def other(domain: str, unique_id: str) -> str | None:
        found = entries.get((domain, unique_id))
        return found.entity_id if found is not None else None

    main = audio = None
    segments, lights = [], []
    all_shown = True
    for (domain, unique_id), e in entries.items():
        if domain != "light":
            continue
        shown = e.hidden_by is None and e.entity_category is None and exposed(e.entity_id)
        if shown:
            lights.append(e.entity_id)
        if (match := _SEGMENT_ID.fullmatch(unique_id)) is None:
            continue
        mac, number = match["mac"], match["segment"]
        main, audio = other("light", mac), other("switch", f"{mac}_audio_reactive")
        all_shown = all_shown and shown
        if shown:
            segments.append(Segment(
                int(number), e.entity_id, other("select", f"{mac}_palette_{number}"), other("number", f"{mac}_speed_{number}"),
            ))
    if not segments:
        return None
    segments.sort(key=lambda s: s.id)
    return Strip(entry.device_id, main, audio, tuple(segments), tuple(sorted(lights)), all_shown or main in lights)


# --- what it is and what it shows ---------------------------------------------


def _available(hass: HomeAssistant, entity_id: str | None) -> Any:
    """The state of an entity that answers, else None."""
    state = hass.states.get(entity_id) if entity_id else None
    return None if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN) else state


def _alive(hass: HomeAssistant, strip: Strip) -> tuple[Segment, ...]:
    """A segment deleted in WLED leaves its light behind, unavailable."""
    return tuple(s for s in strip.segments if _available(hass, s.light) is not None)


def _names(raw: Any) -> list[str]:
    names = [n for n in raw if isinstance(n, str) and n.strip()] if isinstance(raw, (list, tuple)) else []
    return list(dict.fromkeys(n for n in names if n != RESERVED))


def strip_abilities(hass: HomeAssistant, strip: Strip) -> dict[str, Any]:
    """The part of `strip` that changes only with the firmware or the segments."""
    shown = _alive(hass, strip) or strip.segments

    def listed(entity_ids: list[str | None], key: str) -> list[str]:
        for entity_id in entity_ids:
            state = hass.states.get(entity_id) if entity_id else None
            if state is not None and (names := _names((state.attributes or {}).get(key))):
                return names
        return []

    return {
        "audio": _available(hass, strip.audio) is not None,
        "effects": listed([s.light for s in shown], "effect_list"),
        "palettes": listed([s.palette for s in shown], "options"),
        "ids": [s.id for s in shown],
    }


def strip_now(hass: HomeAssistant, strip: Strip) -> dict[str, Any]:
    """`state`, `brightness_pct` and `segments` as they are now."""
    alive = _alive(hass, strip)
    main = _available(hass, strip.main)
    lit = any(_available(hass, s.light).state == STATE_ON for s in alive)
    if not alive:
        state = STATE_UNAVAILABLE
    else:
        state = STATE_ON if lit and (main is None or main.state == STATE_ON) else STATE_OFF
    source = main if main is not None and strip.main_allowed else _available(hass, alive[0].light) if alive else None
    return {
        "state": state,
        "brightness_pct": _brightness(source),
        "segments": [_segment(hass, s) for s in alive or strip.segments],
    }


def _brightness(state: Any) -> int | None:
    raw = (state.attributes or {}).get("brightness") if state is not None else None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    return max(1, min(100, round(raw * 100 / 255)))


def _segment(hass: HomeAssistant, segment: Segment) -> dict[str, Any]:
    light = _available(hass, segment.light)
    palette, speed = _available(hass, segment.palette), _available(hass, segment.speed)
    effect, rgb = _look(hass, light)
    return {
        "id": segment.id,
        "on": light.state == STATE_ON if light is not None else None,
        "effect": effect,
        "palette": palette.state if palette is not None else None,
        "speed": _byte_of(speed.state) if speed is not None else None,
        "rgb": rgb,
    }


def _look(hass: HomeAssistant, light: Any) -> tuple[str | None, list[int] | None]:
    """The effect and the colour. Home Assistant leaves both out of the state
    of a light that is off, but the controller still has them."""
    if light is None:
        return None, None
    attrs = light.attributes or {}
    effect, rgb = attrs.get("effect"), attrs.get("rgb_color")
    if light.state != STATE_ON and (component := hass.data.get(DATA_COMPONENT)) is not None:
        entity = component.get_entity(light.entity_id)
        if entity is not None and entity.available:
            effect, rgb = entity.effect, entity.rgb_color
    good = isinstance(rgb, (list, tuple)) and len(rgb) == 3 and all(isinstance(c, (int, float)) for c in rgb)
    return (effect if isinstance(effect, str) else None), ([int(c) for c in rgb] if good else None)


def _byte_of(raw: Any) -> int | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return int(value) if 0 <= value <= 255 else None


# --- commands -------------------------------------------------------------------

def _main_to_use(hass: HomeAssistant, strip: Strip, *, turning_on: bool) -> str | None:
    """The main light if there is one we may use. Nothing lights up while it is
    off, so a strip that needs it on and may not have it is refused."""
    main = _available(hass, strip.main)
    if main is None or strip.main_allowed:
        return strip.main if main is not None else None
    if turning_on and main.state != STATE_ON:
        raise MainNotExposed
    return None


# (domain, service, data), in the order to call them.
Calls = list[tuple[str, str, dict[str, Any]]]


def switch_calls(hass: HomeAssistant, strip: Strip, service: str, brightness_pct: int | None) -> Calls:
    """Calls that turn the whole strip on or off, or dim it."""
    alive = _alive(hass, strip)
    lights = [s.light for s in alive]
    main = _main_to_use(hass, strip, turning_on=service != "turn_off")
    if service == "turn_off":
        return [("light", "turn_off", {"entity_id": main or lights})]
    level = {} if brightness_pct is None else {"brightness_pct": brightness_pct}
    if main is None:
        return [("light", "turn_on", {"entity_id": lights, **level})]
    calls: Calls = []
    if not any(_available(hass, light).state == STATE_ON for light in lights):
        calls.append(("light", "turn_on", {"entity_id": lights}))
    return [*calls, ("light", "turn_on", {"entity_id": main, **level})]


def set_calls(hass: HomeAssistant, strip: Strip, raw: Any) -> Calls:
    """Calls of our `set_strip`. The palette goes before the effect: the old one
    would flash under the new effect otherwise. The strip ends up on."""
    data: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
    able = strip_abilities(hass, strip)
    alive = {s.id: s for s in _alive(hass, strip)}
    if not any(key in data for key in _SET_KEYS) or set(data) - {*_SET_KEYS, "segments"}:
        raise InvalidStripData
    chosen = list(alive)
    if "segments" in data:
        chosen = data["segments"]
        if not isinstance(chosen, list) or not chosen or not all(_is_int(n) and n in alive for n in chosen):
            raise InvalidStripData
    segments = [alive[n] for n in dict.fromkeys(chosen)]

    calls: Calls = []
    if "audio" in data:
        if data["audio"] is not True or not able["audio"]:
            raise InvalidStripData
        if hass.states.get(strip.audio).state != STATE_ON:
            calls.append(("switch", "turn_on", {"entity_id": strip.audio}))
    if "palette" in data:
        palettes = [s.palette for s in segments if _available(hass, s.palette) is not None]
        if data["palette"] not in able["palettes"] or not palettes:
            raise InvalidStripData
        calls.append(("select", "select_option", {"entity_id": palettes, "option": data["palette"]}))
    if "speed" in data:
        speeds = [s.speed for s in segments if _available(hass, s.speed) is not None]
        if not _is_byte(data["speed"]) or not speeds:
            raise InvalidStripData
        calls.append(("number", "set_value", {"entity_id": speeds, "value": data["speed"]}))

    look: dict[str, Any] = {}
    if "effect" in data:
        if data["effect"] not in able["effects"]:
            raise InvalidStripData
        look["effect"] = data["effect"]
    if "rgb_color" in data:
        rgb = data["rgb_color"]
        if not isinstance(rgb, list) or len(rgb) != 3 or not all(_is_byte(c) for c in rgb):
            raise InvalidStripData
        look["rgb_color"] = rgb
    lights = [s.light for s in segments if look or _available(hass, s.light).state != STATE_ON]
    if lights:
        calls.append(("light", "turn_on", {"entity_id": lights, **look}))
    main = _main_to_use(hass, strip, turning_on=True)
    if main is not None and hass.states.get(main).state != STATE_ON:
        calls.append(("light", "turn_on", {"entity_id": main}))
    return calls


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_byte(value: Any) -> bool:
    return _is_int(value) and 0 <= value <= 255
