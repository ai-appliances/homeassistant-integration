"""WLED strips (ADR-0038). Run: python3 -m unittest discover -s tests"""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import types
from typing import Any
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_channel import (  # noqa: E402  (also installs the Home Assistant stubs)
    FakeHass,
    FakeState,
    FakeWebSocket,
    _make_client,
    ar,
    channel,
    dr,
    er,
)

MAC = "aabbccddeeff"
EFFECTS = ["Solid", "RSVD", "Fire 2012", "Pacifica", "DJ Light"]
PALETTES = ["* Color 1", "Default", "Sunset"]


def _light(entity_id: str, unique_id: str, **more: Any) -> er.RegistryEntry:
    return er.RegistryEntry(entity_id=entity_id, device_id="strip", platform="wled", unique_id=unique_id, **more)


def _hass(segments: int = 3, *, on: bool = True, audio: bool = True, exposed: set[str] | None = None) -> FakeHass:
    """A controller as the `wled` integration shows it; names are not the default ones."""
    state = "on" if on else "off"
    entries, states = [], []
    if segments > 1:
        entries.append(_light("light.main", MAC))
        states.append(FakeState("light.main", state, attributes={"brightness": 128, "supported_color_modes": ["brightness"]}))
    for n in range(segments):
        entries += [
            _light(f"light.part_{n}", f"{MAC}_{n}", aliases={f"alias {n}"}),
            _light(f"select.colours_{n}", f"{MAC}_palette_{n}", entity_category="config"),
            _light(f"number.pace_{n}", f"{MAC}_speed_{n}", entity_category="config"),
            _light(f"number.other_{n}", f"{MAC}_intensity_{n}", entity_category="config"),
        ]
        states += [
            FakeState(f"light.part_{n}", state, attributes={
                "supported_color_modes": ["rgb"], "effect_list": EFFECTS, "brightness": 255,
                "effect": "Pacifica" if on else None, "rgb_color": (1, 2, 3) if on else None,
            }),
            FakeState(f"select.colours_{n}", "Default", attributes={"options": PALETTES}),
            FakeState(f"number.pace_{n}", "128.0"),
            FakeState(f"number.other_{n}", "9"),
        ]
    if audio:
        entries.append(_light("switch.mic", f"{MAC}_audio_reactive", entity_category="config"))
        states.append(FakeState("switch.mic", "off"))
    return FakeHass(
        states=states,
        entities=entries,
        devices=[dr.DeviceEntry(id="strip", name="WLED", area_id="play")],
        areas=[ar.AreaEntry(id="play", name="Игровая")],
        exposed={s.entity_id for s in states if s.domain == "light"} if exposed is None else exposed,
    )


async def _call(hass: FakeHass, service: str, entity_id: str = "light.part_0", **more: Any) -> dict[str, Any]:
    return await _make_client(hass)._execute(  # noqa: SLF001
        {"id": "1", "type": "call_service", "domain": "light", "service": service, "entity_id": entity_id, **more}
    )


def _calls(hass: FakeHass) -> list[tuple[str, str, dict[str, Any]]]:
    return [(domain, service, data) for domain, service, data, _ in hass.services.calls]


class TestStripRegistry(unittest.TestCase):
    def _items(self, hass: FakeHass) -> list[dict[str, Any]]:
        return _make_client(hass).registry()["appliances"]

    def test_one_appliance_for_the_whole_controller(self) -> None:
        items = self._items(_hass())
        self.assertEqual([i["entity_id"] for i in items], ["light.part_0"])
        item = items[0]
        self.assertEqual((item["name"], item["area"], item["state"]), ("WLED", "Игровая", "on"))
        self.assertEqual(item["aliases"], ["alias 0", "alias 1", "alias 2"])
        self.assertEqual((item["color"], item["color_temp"], item["brightness"]), (True, False, True))
        self.assertEqual(item["strip"]["effects"], ["Solid", "Fire 2012", "Pacifica", "DJ Light"])
        self.assertEqual(item["strip"]["palettes"], PALETTES)
        self.assertEqual((item["strip"]["audio"], item["strip"]["brightness_pct"]), (True, 50))
        self.assertEqual(
            item["strip"]["segments"],
            [{"id": n, "on": True, "effect": "Pacifica", "palette": "Default", "speed": 128, "rgb": [1, 2, 3]} for n in range(3)],
        )

    def test_features(self) -> None:
        self.assertIn("strip", channel.FEATURES)

    def test_hidden_segments_are_not_shown(self) -> None:
        item = self._items(_hass(exposed={"light.main", "light.part_2"}))[0]
        self.assertEqual(item["entity_id"], "light.part_2")
        self.assertEqual([s["id"] for s in item["strip"]["segments"]], [2])

    def test_only_the_main_light_is_a_plain_light(self) -> None:
        items = self._items(_hass(exposed={"light.main"}))
        self.assertEqual([(i["entity_id"], "strip" in i) for i in items], [("light.main", False)])

    def test_segments_are_ordered_by_number(self) -> None:
        item = self._items(_hass(12))[0]
        self.assertEqual([s["id"] for s in item["strip"]["segments"]], list(range(12)))

    def test_the_name_of_a_renamed_light_keeps_working(self) -> None:
        hass = _hass()
        hass._entities.async_get("light.part_0").name = "Лента"  # noqa: SLF001
        self.assertIn("Лента", self._items(hass)[0]["aliases"])

    def test_disabled_palette_and_speed_are_null(self) -> None:
        hass = _hass(1)
        for entity_id in ("select.colours_0", "number.pace_0"):
            hass._entities.async_get(entity_id).disabled_by = "user"  # noqa: SLF001
        strip = self._items(hass)[0]["strip"]
        self.assertEqual((strip["palettes"], strip["segments"][0]["palette"], strip["segments"][0]["speed"]), ([], None, None))

    def test_other_integrations_stay_plain(self) -> None:
        hass = _hass(1)
        hass._entities.async_get("light.part_0").platform = "hue"  # noqa: SLF001
        self.assertNotIn("strip", self._items(hass)[0])

    def test_an_off_light_still_tells_its_effect(self) -> None:
        hass = _hass(1, on=False)
        entity = types.SimpleNamespace(available=True, effect="Solid", rgb_color=(9, 8, 7))
        hass.data["light"] = types.SimpleNamespace(get_entity=lambda entity_id: entity)
        segment = self._items(hass)[0]["strip"]["segments"][0]
        self.assertEqual((segment["on"], segment["effect"], segment["rgb"]), (False, "Solid", [9, 8, 7]))


class TestStripCommands(unittest.IsolatedAsyncioTestCase):
    async def test_everything_at_once_in_order(self) -> None:
        hass = _hass()
        result = await _call(
            hass, "set_strip", data={"effect": "DJ Light", "palette": "Sunset", "speed": 200, "rgb_color": [255, 0, 0], "audio": True}
        )
        lights = ["light.part_0", "light.part_1", "light.part_2"]
        self.assertEqual(_calls(hass), [
            ("switch", "turn_on", {"entity_id": "switch.mic"}),
            ("select", "select_option", {"entity_id": ["select.colours_0", "select.colours_1", "select.colours_2"], "option": "Sunset"}),
            ("number", "set_value", {"entity_id": ["number.pace_0", "number.pace_1", "number.pace_2"], "value": 200}),
            ("light", "turn_on", {"entity_id": lights, "effect": "DJ Light", "rgb_color": [255, 0, 0]}),
        ])
        self.assertEqual((result["ok"], result["state"], result["brightness_pct"], len(result["segments"])), (True, "on", 50, 3))

    async def test_one_segment(self) -> None:
        hass = _hass()
        await _call(hass, "set_strip", data={"palette": "Sunset", "segments": [1]})
        self.assertEqual(_calls(hass), [("select", "select_option", {"entity_id": ["select.colours_1"], "option": "Sunset"})])

    async def test_a_choice_turns_an_off_strip_on(self) -> None:
        hass = _hass(2, on=False)
        await _call(hass, "set_strip", data={"palette": "Sunset"})
        self.assertEqual(_calls(hass)[1:], [
            ("light", "turn_on", {"entity_id": ["light.part_0", "light.part_1"]}),
            ("light", "turn_on", {"entity_id": "light.main"}),
        ])

    async def test_hidden_segments_are_not_touched(self) -> None:
        hass = _hass(exposed={"light.main", "light.part_0"})
        await _call(hass, "set_strip", data={"effect": "Solid"})
        self.assertEqual(_calls(hass), [("light", "turn_on", {"entity_id": ["light.part_0"], "effect": "Solid"})])
        hass.services.calls.clear()
        self.assertEqual((await _call(hass, "set_strip", data={"effect": "Solid", "segments": [1]}))["error"], "invalid_data")
        self.assertEqual(hass.services.calls, [])

    async def test_bad_data_changes_nothing(self) -> None:
        for data in (
            None, {}, {"segments": [0]}, {"effect": "Nope"}, {"effect": "RSVD"}, {"effect": ["Solid"]}, {"palette": "Nope"},
            {"speed": 256}, {"speed": -1}, {"speed": True}, {"speed": 1.5}, {"rgb_color": [1, 2]}, {"rgb_color": [0, 0, 256]}, {"rgb_color": "red"},
            {"audio": False}, {"effect": "Solid", "segments": []}, {"effect": "Solid", "segments": [9]}, {"effect": "Solid", "segments": [True]},
            {"effect": "Solid", "segments": [[0]]}, {"effect": "Solid", "extra": 1}, {"palette": "Sunset", "speed": 999},
        ):
            with self.subTest(data=data):
                hass = _hass()
                self.assertEqual(await _call(hass, "set_strip", data=data), {"id": "1", "ok": False, "error": "invalid_data"})
                self.assertEqual(hass.services.calls, [])

    async def test_no_microphone(self) -> None:
        hass = _hass(audio=False)
        self.assertEqual((await _call(hass, "set_strip", data={"audio": True}))["error"], "invalid_data")

    async def test_on_off_and_brightness_go_to_the_main_light(self) -> None:
        hass = _hass()
        await _call(hass, "turn_on", data={"brightness_pct": 30})
        await _call(hass, "turn_off")
        self.assertEqual(_calls(hass), [
            ("light", "turn_on", {"entity_id": "light.main", "brightness_pct": 30}),
            ("light", "turn_off", {"entity_id": "light.main"}),
        ])

    async def test_turn_on_lights_the_segments_when_none_is_lit(self) -> None:
        hass = _hass(2, on=False)
        await _call(hass, "turn_on")
        self.assertEqual(_calls(hass), [
            ("light", "turn_on", {"entity_id": ["light.part_0", "light.part_1"]}),
            ("light", "turn_on", {"entity_id": "light.main"}),
        ])

    async def test_an_unexposed_main_light_is_not_used_when_a_segment_is_hidden(self) -> None:
        hass = _hass(exposed={"light.part_1"})
        one = {"entity_id": ["light.part_1"]}
        for service, data in (("turn_off", None), ("turn_on", {"brightness_pct": 30}), ("set_strip", {"effect": "Solid"})):
            self.assertTrue((await _call(hass, service, "light.part_1", data=data))["ok"])
        self.assertEqual(_calls(hass), [
            ("light", "turn_off", one),
            ("light", "turn_on", {**one, "brightness_pct": 30}),
            ("light", "turn_on", {**one, "effect": "Solid"}),
        ])
        self.assertEqual(_make_client(hass).registry()["appliances"][0]["strip"]["brightness_pct"], 100)

        hass = _hass(on=False, exposed={"light.part_1"})
        for service, data in (("turn_on", None), ("set_strip", {"effect": "Solid"})):
            self.assertEqual((await _call(hass, service, "light.part_1", data=data))["error"], "not_exposed")
        self.assertEqual(hass.services.calls, [])

    async def test_an_unexposed_main_light_is_used_when_all_segments_are_exposed(self) -> None:
        hass = _hass(2, exposed={"light.part_0", "light.part_1"})
        await _call(hass, "turn_off")
        self.assertEqual(_calls(hass), [("light", "turn_off", {"entity_id": "light.main"})])

    async def test_one_segment_without_a_main_light(self) -> None:
        hass = _hass(1)
        await _call(hass, "turn_on", data={"brightness_pct": 30})
        await _call(hass, "turn_off")
        self.assertEqual(_calls(hass), [
            ("light", "turn_on", {"entity_id": ["light.part_0"], "brightness_pct": 30}),
            ("light", "turn_off", {"entity_id": ["light.part_0"]}),
        ])

    async def test_only_if_on(self) -> None:
        hass = _hass(on=False)
        self.assertEqual(await _call(hass, "set_strip", data={"effect": "Solid"}, only_if_on=True), {"id": "1", "ok": True, "skipped": True})
        self.assertEqual(hass.services.calls, [])

    async def test_errors(self) -> None:
        hass = _hass()
        for state in hass.states.async_all():
            state.state = "unavailable"
        self.assertEqual((await _call(hass, "set_strip", data={"effect": "Solid"}))["error"], "unavailable")

        hass = _hass()
        hass.services.side_effect = lambda *args: (_ for _ in ()).throw(RuntimeError("no answer"))
        self.assertEqual((await _call(hass, "set_strip", data={"effect": "Solid"}))["error"], "service_failed")

        hass = _hass()
        hass._entities.async_get("light.part_0").platform = "hue"  # noqa: SLF001
        self.assertEqual((await _call(hass, "set_strip", data={"effect": "Solid"}))["error"], "unsupported_feature")

        hass = _hass(exposed={"light.part_1"})
        self.assertEqual((await _call(hass, "set_strip", data={"effect": "Solid"}))["error"], "not_exposed")


class TestStripStates(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        saved = channel.STATES_DEBOUNCE_SECONDS, channel.REGISTRY_DEBOUNCE_SECONDS
        channel.STATES_DEBOUNCE_SECONDS = channel.REGISTRY_DEBOUNCE_SECONDS = 0.01

        def restore() -> None:
            channel.STATES_DEBOUNCE_SECONDS, channel.REGISTRY_DEBOUNCE_SECONDS = saved

        self.addCleanup(restore)
        self.hass = _hass()
        self.client = _make_client(self.hass)
        self.ws = self.client._ws = FakeWebSocket()  # noqa: SLF001
        await self.client._send_registry()  # noqa: SLF001
        self.ws.sent.clear()

    async def _change(self, entity_id: str, state: str | None = None, **attributes: Any) -> list[dict[str, Any]]:
        now = self.hass.states.get(entity_id)
        now.state = state or now.state
        now.attributes.update(attributes)
        self.client._state_changed(types.SimpleNamespace(data={"entity_id": entity_id, "new_state": now}))  # noqa: SLF001
        await asyncio.sleep(0.05)
        sent, self.ws.sent = self.ws.sent, []
        return sent

    async def test_palette_speed_and_segments_are_reported_for_the_strip(self) -> None:
        for entity_id, state, key, want in (("select.colours_2", "Sunset", "palette", "Sunset"), ("number.pace_2", "10", "speed", 10)):
            sent = await self._change(entity_id, state)
            self.assertEqual([(m["type"], [s["entity_id"] for s in m["states"]]) for m in sent], [("states", ["light.part_0"])])
            self.assertEqual(sent[0]["states"][0]["segments"][2][key], want)
        sent = await self._change("light.main", "off", brightness=None)
        self.assertEqual((sent[0]["states"][0]["state"], sent[0]["states"][0]["brightness_pct"]), ("off", None))

    async def test_what_is_not_shown_is_not_sent(self) -> None:
        self.assertEqual(await self._change("number.other_0", "77"), [])
        self.assertEqual(await self._change("select.colours_0"), [])

    async def test_a_lost_segment_or_new_effects_send_the_registry(self) -> None:
        sent = await self._change("light.part_2", "unavailable")
        registry = [m for m in sent if m["type"] == "registry"]
        self.assertEqual([s["id"] for s in registry[-1]["appliances"][0]["strip"]["segments"]], [0, 1])
        sent = await self._change("light.part_0", effect_list=[*EFFECTS, "New"])
        self.assertIn("New", [m for m in sent if m["type"] == "registry"][-1]["appliances"][0]["strip"]["effects"])

    async def test_a_controller_without_power_is_unavailable(self) -> None:
        for state in self.hass.states.async_all():
            state.state = "unavailable"
        sent = await self._change("light.part_0")
        self.assertEqual([(m["type"], m["states"][0]["state"]) for m in sent], [("states", "unavailable")])
        item = self.client.registry()["appliances"][0]
        self.assertEqual((len(item["strip"]["effects"]), len(item["strip"]["segments"])), (4, 3))


if __name__ == "__main__":
    unittest.main()
