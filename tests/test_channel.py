"""Unit tests for AI Appliances WebSocket channel (ADR-0027 §1, Issue #350)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from enum import Enum, IntFlag, StrEnum
from pathlib import Path
import sys
import types
from typing import Any
import unittest


def _install_ha_stubs() -> None:
    """Install minimal Home Assistant and aiohttp stubs when HA is not installed."""
    if "homeassistant" in sys.modules:
        return

    root_dir = Path(__file__).resolve().parents[1]
    if str(root_dir) not in sys.path:
        sys.path.insert(0, str(root_dir))

    # aiohttp stub
    aiohttp_mod = types.ModuleType("aiohttp")

    class ClientError(Exception):
        pass

    class WSServerHandshakeError(Exception):
        def __init__(self, status: int = 401) -> None:
            super().__init__(f"HTTP {status}")
            self.status = status

    class WSMsgType(Enum):
        TEXT = "text"
        ERROR = "error"
        CLOSE = "close"

    class ClientWebSocketResponse:
        closed = False
        close_code = None

        async def send_json(self, data: Any) -> None:
            pass

    aiohttp_mod.ClientError = ClientError
    aiohttp_mod.WSServerHandshakeError = WSServerHandshakeError
    aiohttp_mod.WSMsgType = WSMsgType
    aiohttp_mod.ClientWebSocketResponse = ClientWebSocketResponse
    sys.modules["aiohttp"] = aiohttp_mod

    # homeassistant package tree
    def _pkg(name: str) -> types.ModuleType:
        mod = types.ModuleType(name)
        mod.__path__ = []  # type: ignore[attr-defined]
        sys.modules[name] = mod
        return mod

    ha = _pkg("homeassistant")
    ha_components = _pkg("homeassistant.components")
    ha_components_ha = _pkg("homeassistant.components.homeassistant")
    ha_helpers = _pkg("homeassistant.helpers")

    # homeassistant.core
    core = types.ModuleType("homeassistant.core")

    class HomeAssistant:
        pass

    def callback(func: Any) -> Any:
        return func

    core.HomeAssistant = HomeAssistant
    core.callback = callback
    sys.modules["homeassistant.core"] = core

    # homeassistant.const
    const = types.ModuleType("homeassistant.const")
    const.ATTR_DEVICE_CLASS = "device_class"
    const.ATTR_SUPPORTED_FEATURES = "supported_features"
    const.ATTR_TEMPERATURE = "temperature"
    const.ATTR_UNIT_OF_MEASUREMENT = "unit_of_measurement"
    const.EVENT_STATE_CHANGED = "state_changed"
    const.STATE_OFF = "off"
    const.STATE_ON = "on"
    const.STATE_UNAVAILABLE = "unavailable"
    const.STATE_UNKNOWN = "unknown"

    class UnitOfTemperature(StrEnum):
        CELSIUS = "°C"
        FAHRENHEIT = "°F"

    const.UnitOfTemperature = UnitOfTemperature
    sys.modules["homeassistant.const"] = const

    # homeassistant.components.climate (exact HA 2026.10.4 values)
    climate = types.ModuleType("homeassistant.components.climate")
    climate.ATTR_CURRENT_TEMPERATURE = "current_temperature"
    climate.ATTR_HVAC_MODE = "hvac_mode"
    climate.ATTR_HVAC_MODES = "hvac_modes"
    climate.ATTR_MAX_TEMP = "max_temp"
    climate.ATTR_MIN_TEMP = "min_temp"
    climate.ATTR_TARGET_TEMP_STEP = "target_temp_step"

    class ClimateEntityFeature(IntFlag):
        TARGET_TEMPERATURE = 1
        TURN_OFF = 128
        TURN_ON = 256

    class HVACMode(StrEnum):
        OFF = "off"
        HEAT = "heat"
        COOL = "cool"
        HEAT_COOL = "heat_cool"
        AUTO = "auto"
        DRY = "dry"
        FAN_ONLY = "fan_only"

    climate.ClimateEntityFeature = ClimateEntityFeature
    climate.HVACMode = HVACMode
    sys.modules["homeassistant.components.climate"] = climate
    ha_components.climate = climate

    # homeassistant.exceptions
    exc = types.ModuleType("homeassistant.exceptions")

    class ConfigEntryAuthFailed(Exception):
        pass

    class ConfigEntryNotReady(Exception):
        pass

    exc.ConfigEntryAuthFailed = ConfigEntryAuthFailed
    exc.ConfigEntryNotReady = ConfigEntryNotReady
    sys.modules["homeassistant.exceptions"] = exc

    # homeassistant.config_entries
    ce = types.ModuleType("homeassistant.config_entries")

    class ConfigEntry:
        pass

    ce.ConfigEntry = ConfigEntry
    sys.modules["homeassistant.config_entries"] = ce

    # homeassistant.components.light
    light = types.ModuleType("homeassistant.components.light")

    class ColorMode(StrEnum):
        HS = "hs"
        XY = "xy"
        RGB = "rgb"
        RGBW = "rgbw"
        RGBWW = "rgbww"
        COLOR_TEMP = "color_temp"

    light.ATTR_SUPPORTED_COLOR_MODES = "supported_color_modes"
    light.ColorMode = ColorMode
    light.DATA_COMPONENT = "light"
    sys.modules["homeassistant.components.light"] = light
    ha_components.light = light

    # homeassistant.components.vacuum (exact HA 2026.10.4 bit values)
    vacuum = types.ModuleType("homeassistant.components.vacuum")

    class VacuumEntityFeature(IntFlag):
        PAUSE = 4
        STOP = 8
        RETURN_HOME = 16
        LOCATE = 512
        STATE = 4096
        START = 8192
        CLEAN_AREA = 16384

    vacuum.VacuumEntityFeature = VacuumEntityFeature
    sys.modules["homeassistant.components.vacuum"] = vacuum
    ha_components.vacuum = vacuum

    # homeassistant.components.homeassistant.exposed_entities
    exposed = types.ModuleType("homeassistant.components.homeassistant.exposed_entities")

    def async_should_expose(hass: Any, assistant: str, entity_id: str) -> bool:
        return entity_id in hass._exposed

    def async_listen_entity_updates(hass: Any, assistant: str, listener: Any) -> Any:
        hass._exposed_listeners.append(listener)
        return lambda: hass._exposed_listeners.remove(listener)

    exposed.async_should_expose = async_should_expose
    exposed.async_listen_entity_updates = async_listen_entity_updates
    sys.modules["homeassistant.components.homeassistant.exposed_entities"] = exposed
    ha_components_ha.exposed_entities = exposed

    # homeassistant.helpers.area_registry
    ar = types.ModuleType("homeassistant.helpers.area_registry")
    ar.EVENT_AREA_REGISTRY_UPDATED = "area_registry_updated"

    @dataclass
    class AreaEntry:
        id: str
        name: str
        aliases: set[str] = field(default_factory=set)
        floor_id: str | None = None

    class AreaRegistry:
        def __init__(self, areas: list[AreaEntry] | None = None) -> None:
            self._areas: dict[str, AreaEntry] = {a.id: a for a in (areas or [])}

        def async_list_areas(self) -> list[AreaEntry]:
            return list(self._areas.values())

        def async_get_area(self, area_id: str) -> AreaEntry | None:
            return self._areas.get(area_id)

    ar.AreaEntry = AreaEntry
    ar.AreaRegistry = AreaRegistry
    ar.async_get = lambda hass: hass._areas
    sys.modules["homeassistant.helpers.area_registry"] = ar
    ha_helpers.area_registry = ar

    # homeassistant.helpers.floor_registry
    fr = types.ModuleType("homeassistant.helpers.floor_registry")
    fr.EVENT_FLOOR_REGISTRY_UPDATED = "floor_registry_updated"

    @dataclass
    class FloorEntry:
        floor_id: str
        name: str
        level: int | None = None
        aliases: set[str] = field(default_factory=set)

    class FloorRegistry:
        def __init__(self, floors: list[FloorEntry] | None = None) -> None:
            self._floors: dict[str, FloorEntry] = {f.floor_id: f for f in (floors or [])}

        def async_list_floors(self) -> list[FloorEntry]:
            return list(self._floors.values())

        def async_get_floor(self, floor_id: str) -> FloorEntry | None:
            return self._floors.get(floor_id)

    fr.FloorEntry = FloorEntry
    fr.FloorRegistry = FloorRegistry
    fr.async_get = lambda hass: hass._floors
    sys.modules["homeassistant.helpers.floor_registry"] = fr
    ha_helpers.floor_registry = fr

    # homeassistant.helpers.device_registry
    dr = types.ModuleType("homeassistant.helpers.device_registry")
    dr.EVENT_DEVICE_REGISTRY_UPDATED = "device_registry_updated"

    @dataclass
    class DeviceEntry:
        id: str
        area_id: str | None = None
        name: str | None = None
        name_by_user: str | None = None

    class DeviceRegistry:
        def __init__(self, devices: list[DeviceEntry] | None = None) -> None:
            self._devices: dict[str, DeviceEntry] = {d.id: d for d in (devices or [])}

        def async_get(self, device_id: str) -> DeviceEntry | None:
            return self._devices.get(device_id)

    dr.DeviceEntry = DeviceEntry
    dr.DeviceRegistry = DeviceRegistry
    dr.async_get = lambda hass: hass._devices
    sys.modules["homeassistant.helpers.device_registry"] = dr
    ha_helpers.device_registry = dr

    # homeassistant.helpers.entity_registry
    er = types.ModuleType("homeassistant.helpers.entity_registry")
    er.EVENT_ENTITY_REGISTRY_UPDATED = "entity_registry_updated"

    @dataclass
    class RegistryEntry:
        entity_id: str
        domain: str = ""
        device_id: str | None = None
        area_id: str | None = None
        aliases: set[Any] = field(default_factory=set)
        entity_category: str | None = None
        hidden_by: str | None = None
        disabled_by: str | None = None
        device_class: str | None = None
        original_device_class: str | None = None
        original_name: str | None = None
        name: str | None = None
        platform: str = ""
        unique_id: str = ""
        options: dict[str, Any] = field(default_factory=dict)

        def __post_init__(self) -> None:
            if not self.domain and "." in self.entity_id:
                self.domain = self.entity_id.split(".", 1)[0]

    class EntityRegistry:
        def __init__(self, entries: list[RegistryEntry] | None = None) -> None:
            self._entries: dict[str, RegistryEntry] = {e.entity_id: e for e in (entries or [])}

        def async_get(self, entity_id: str) -> RegistryEntry | None:
            return self._entries.get(entity_id)

    def async_entries_for_device(
        registry: EntityRegistry,
        device_id: str,
        include_disabled_entities: bool = False,
    ) -> list[RegistryEntry]:
        return [
            e
            for e in registry._entries.values()
            if e.device_id == device_id and (include_disabled_entities or e.disabled_by is None)
        ]

    er.RegistryEntry = RegistryEntry
    er.EntityRegistry = EntityRegistry
    er.async_get = lambda hass: hass._entities
    er.async_entries_for_device = async_entries_for_device
    sys.modules["homeassistant.helpers.entity_registry"] = er
    ha_helpers.entity_registry = er

    # Remaining helper stubs imported by channel.py / oauth.py / __init__.py
    aio_client = types.ModuleType("homeassistant.helpers.aiohttp_client")
    aio_client.async_get_clientsession = lambda hass: None
    sys.modules["homeassistant.helpers.aiohttp_client"] = aio_client

    oauth_flow = types.ModuleType("homeassistant.helpers.config_entry_oauth2_flow")

    class LocalOAuth2ImplementationWithPkce:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

    class OAuth2Session:
        token: dict[str, Any] = {}

        async def async_ensure_token_valid(self) -> None:
            pass

    class OAuth2TokenRequestError(Exception):
        pass

    class OAuth2TokenRequestReauthError(Exception):
        pass

    oauth_flow.LocalOAuth2ImplementationWithPkce = LocalOAuth2ImplementationWithPkce
    oauth_flow.OAuth2Session = OAuth2Session
    oauth_flow.OAuth2TokenRequestError = OAuth2TokenRequestError
    oauth_flow.OAuth2TokenRequestReauthError = OAuth2TokenRequestReauthError
    oauth_flow.async_register_implementation = lambda *args, **kwargs: None
    oauth_flow.async_get_config_entry_implementation = lambda *args, **kwargs: None
    sys.modules["homeassistant.helpers.config_entry_oauth2_flow"] = oauth_flow

    start_mod = types.ModuleType("homeassistant.helpers.start")
    start_mod.async_at_started = lambda hass, cb: cb(hass)
    sys.modules["homeassistant.helpers.start"] = start_mod

    ha.components = ha_components
    ha.helpers = ha_helpers


_install_ha_stubs()

from homeassistant.components.light import ColorMode  # noqa: E402
from homeassistant.components.vacuum import VacuumEntityFeature  # noqa: E402
from homeassistant.helpers import (  # noqa: E402
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
)

from custom_components.ai_appliances import channel  # noqa: E402
from custom_components.ai_appliances.channel import ChannelClient  # noqa: E402
from custom_components.ai_appliances.const import (  # noqa: E402
    ALLOWED_SERVICES,
    CONTROL_DOMAINS,
    VACUUM_CAPABILITY_FEATURES,
)
from custom_components.ai_appliances.oauth import StaticChannelAuth  # noqa: E402


@dataclass
class FakeState:
    entity_id: str
    state: str
    name: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)

    @property
    def domain(self) -> str:
        return self.entity_id.split(".", 1)[0]

    def __post_init__(self) -> None:
        if not self.name:
            self.name = self.entity_id.split(".", 1)[-1]


class FakeStates:
    def __init__(self, states: list[FakeState] | None = None) -> None:
        self._states: dict[str, FakeState] = {s.entity_id: s for s in (states or [])}

    def async_all(self) -> list[FakeState]:
        return list(self._states.values())

    def get(self, entity_id: str) -> FakeState | None:
        return self._states.get(entity_id)


class FakeServices:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any], bool]] = []
        self.side_effect: Any = None

    async def async_call(
        self,
        domain: str,
        service: str,
        service_data: dict[str, Any],
        blocking: bool = False,
    ) -> None:
        self.calls.append((domain, service, service_data, blocking))
        if self.side_effect is not None:
            result = self.side_effect(domain, service, service_data, blocking)
            if asyncio.iscoroutine(result):
                await result


class FakeBus:
    def __init__(self) -> None:
        self.listeners: dict[str, list[Any]] = {}

    def async_listen(self, event_type: str, listener: Any) -> Any:
        self.listeners.setdefault(event_type, []).append(listener)
        return lambda: self.listeners[event_type].remove(listener)

    def fire(self, event_type: str) -> None:
        for listener in list(self.listeners.get(event_type, [])):
            listener(None)


class FakeHass:
    def __init__(
        self,
        *,
        states: list[FakeState] | None = None,
        entities: list[er.RegistryEntry] | None = None,
        devices: list[dr.DeviceEntry] | None = None,
        areas: list[ar.AreaEntry] | None = None,
        floors: list[fr.FloorEntry] | None = None,
        exposed: set[str] | None = None,
    ) -> None:
        self.states = FakeStates(states)
        self.services = FakeServices()
        self.bus = FakeBus()
        self.data: dict[str, Any] = {}
        self.config = types.SimpleNamespace(units=types.SimpleNamespace(temperature_unit="°C"))
        self._entities = er.EntityRegistry(entities)
        self._devices = dr.DeviceRegistry(devices)
        self._areas = ar.AreaRegistry(areas)
        self._floors = fr.FloorRegistry(floors)
        self._exposed: set[str] = set(exposed or ())
        self._exposed_listeners: list[Any] = []

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        return asyncio.get_running_loop()

    def async_create_task(self, coro: Any) -> asyncio.Task[Any]:
        return asyncio.create_task(coro)


class FakeWebSocket:
    def __init__(self) -> None:
        self.closed = False
        self.sent: list[dict[str, Any]] = []

    async def send_json(self, data: dict[str, Any]) -> None:
        self.sent.append(data)


def _make_client(hass: FakeHass) -> ChannelClient:
    return ChannelClient(hass, "wss://example.test/ha-channel", StaticChannelAuth("tok"))


class TestConstants(unittest.TestCase):
    def test_domains_and_allowed_services(self) -> None:
        self.assertEqual(CONTROL_DOMAINS, {"light", "switch", "fan", "vacuum", "climate"})
        self.assertEqual(ALLOWED_SERVICES["light"], frozenset({"turn_on", "turn_off", "set_strip"}))
        self.assertEqual(ALLOWED_SERVICES["switch"], frozenset({"turn_on", "turn_off"}))
        self.assertEqual(ALLOWED_SERVICES["fan"], frozenset({"turn_on", "turn_off"}))
        self.assertEqual(
            ALLOWED_SERVICES["vacuum"],
            frozenset({"start", "pause", "stop", "return_to_base", "locate", "clean_area"}),
        )
        self.assertEqual(
            [name for name, _ in VACUUM_CAPABILITY_FEATURES],
            ["start", "pause", "stop", "return_to_base", "locate", "clean_area"],
        )


class TestRegistry(unittest.IsolatedAsyncioTestCase):
    def test_registry_areas_floors_appliances_and_vacuum_fields(self) -> None:
        floor_1 = fr.FloorEntry(floor_id="f1", name="First Floor", level=1, aliases={"1F", object()})  # type: ignore[arg-type]
        floor_empty = fr.FloorEntry(floor_id="f2", name="Attic", level=None, aliases=set())
        area_kitchen = ar.AreaEntry(id="kitchen", name="Kitchen", aliases={"Kuhnya", 42}, floor_id="f1")  # type: ignore[arg-type]
        area_hall = ar.AreaEntry(id="hall", name="Hall", aliases=set(), floor_id="f1")
        area_empty = ar.AreaEntry(id="toilet", name="Toilet", aliases={"WC"}, floor_id=None)

        dev_vac = dr.DeviceEntry(id="dev_vac", area_id="hall")
        dev_light = dr.DeviceEntry(id="dev_light", area_id="kitchen")

        vac_features = (
            VacuumEntityFeature.START
            | VacuumEntityFeature.PAUSE
            | VacuumEntityFeature.STOP
            | VacuumEntityFeature.RETURN_HOME
            | VacuumEntityFeature.CLEAN_AREA
        )
        entries = [
            er.RegistryEntry(
                entity_id="vacuum.x20",
                device_id="dev_vac",
                area_id=None,  # resolved via device fallback
                aliases={"Robot", object()},  # type: ignore[arg-type]
                options={
                    "vacuum": {
                        "area_mapping": {
                            "kitchen": ["16"],
                            "hall": ["17", "18"],
                            "toilet": [],  # empty segments -> excluded
                            "deleted_area": ["19"],  # missing in area_registry -> excluded
                        }
                    }
                },
            ),
            # Diagnostic battery sensor on the same device: NOT exposed, MUST NOT enter registry
            er.RegistryEntry(
                entity_id="sensor.x20_battery",
                device_id="dev_vac",
                entity_category="diagnostic",
                original_device_class="battery",
            ),
            # Unexposed battery sensor with entity_category=None (like xiaomi_vac on HA): NOT exposed
            er.RegistryEntry(
                entity_id="sensor.x20_battery_plain",
                device_id="dev_vac",
                entity_category=None,
                original_device_class="battery",
            ),
            # Hidden exposed sensor: MUST NOT enter registry
            er.RegistryEntry(
                entity_id="sensor.hidden_temp",
                hidden_by="user",
            ),
            # Exposed light on device
            er.RegistryEntry(
                entity_id="light.kitchen_main",
                device_id="dev_light",
                area_id="kitchen",
                aliases={"Overhead"},
            ),
            # Exposed entity pointing to deleted area -> area_id must be None
            er.RegistryEntry(
                entity_id="switch.orphan",
                area_id="nonexistent_area",
            ),
        ]
        states = [
            FakeState(
                "vacuum.x20",
                "docked",
                name="Vacuum",
                attributes={"supported_features": vac_features},
            ),
            FakeState(
                "sensor.x20_battery",
                "84",
                attributes={"device_class": "battery", "unit_of_measurement": "%"},
            ),
            FakeState(
                "sensor.x20_battery_plain",
                "84",
                attributes={"device_class": "battery", "unit_of_measurement": "%"},
            ),
            FakeState("sensor.hidden_temp", "22", attributes={"unit_of_measurement": "°C"}),
            FakeState(
                "light.kitchen_main",
                "on",
                name="Kitchen Light",
                attributes={"supported_color_modes": [ColorMode.RGB, ColorMode.COLOR_TEMP]},
            ),
            FakeState("switch.orphan", "off", name="Orphan Switch"),
            FakeState("lock.front_door", "locked", name="Front Lock"),
        ]
        hass = FakeHass(
            states=states,
            entities=entries,
            devices=[dev_vac, dev_light],
            areas=[area_kitchen, area_hall, area_empty],
            floors=[floor_1, floor_empty],
            exposed={
                "vacuum.x20",
                "sensor.hidden_temp",
                "light.kitchen_main",
                "switch.orphan",
                "lock.front_door",
            },
        )
        client = _make_client(hass)
        snap = client.registry()

        self.assertEqual(snap["type"], "registry")
        self.assertNotIn("protocol_version", snap)

        # All areas (including empty toilet) and all floors (including empty Attic)
        self.assertEqual(
            snap["areas"],
            [
                {"area_id": "kitchen", "name": "Kitchen", "aliases": ["Kuhnya"], "floor_id": "f1"},
                {"area_id": "hall", "name": "Hall", "aliases": [], "floor_id": "f1"},
                {"area_id": "toilet", "name": "Toilet", "aliases": ["WC"], "floor_id": None},
            ],
        )
        self.assertEqual(
            snap["floors"],
            [
                {"floor_id": "f1", "name": "First Floor", "level": 1, "aliases": ["1F"]},
                {"floor_id": "f2", "name": "Attic", "level": None, "aliases": []},
            ],
        )

        by_id = {item["entity_id"]: item for item in snap["appliances"]}
        self.assertEqual(set(by_id), {"vacuum.x20", "light.kitchen_main", "switch.orphan"})
        self.assertNotIn("sensor.x20_battery", by_id)
        self.assertNotIn("sensor.x20_battery_plain", by_id)
        self.assertNotIn("lock.front_door", by_id)

        vac = by_id["vacuum.x20"]
        self.assertEqual(vac["area_id"], "hall")
        self.assertEqual(vac["area"], "Hall")
        self.assertEqual(vac["floor"], "First Floor")
        self.assertNotIn("floor_id", vac)
        self.assertNotIn("supported_features", vac)
        self.assertEqual(vac["aliases"], ["Robot"])
        self.assertEqual(vac["capabilities"], ["start", "pause", "stop", "return_to_base", "clean_area"])
        self.assertEqual(vac["cleanable_area_ids"], ["kitchen", "hall"])

        light = by_id["light.kitchen_main"]
        self.assertEqual(light["area_id"], "kitchen")
        self.assertEqual(light["area"], "Kitchen")
        self.assertEqual(light["floor"], "First Floor")
        self.assertNotIn("floor_id", light)
        self.assertTrue(light["color"])
        self.assertTrue(light["color_temp"])

        orphan = by_id["switch.orphan"]
        self.assertIsNone(orphan["area_id"])
        self.assertEqual(orphan["area"], "")
        self.assertEqual(orphan["floor"], "")

    def test_vacuum_registry_resilience_to_missing_or_malformed_metadata(self) -> None:
        entries = [
            er.RegistryEntry(entity_id="vacuum.no_opts", options=None),  # type: ignore[arg-type]
            er.RegistryEntry(entity_id="vacuum.bad_opts", options={"vacuum": "not-a-dict"}),
            er.RegistryEntry(entity_id="vacuum.bad_map", options={"vacuum": {"area_mapping": []}}),
        ]
        states = [
            FakeState("vacuum.no_opts", "idle", attributes={"supported_features": True}),
            FakeState("vacuum.bad_opts", "idle", attributes={"supported_features": "8192"}),
            FakeState("vacuum.bad_map", "idle", attributes={}),
        ]
        hass = FakeHass(
            states=states,
            entities=entries,
            exposed={"vacuum.no_opts", "vacuum.bad_opts", "vacuum.bad_map"},
        )
        snap = _make_client(hass).registry()
        for app in snap["appliances"]:
            self.assertEqual(app["capabilities"], [])
            self.assertEqual(app["cleanable_area_ids"], [])

    def test_explicitly_exposed_non_diagnostic_battery_sensor_and_entity_area_override(self) -> None:
        areas = [
            ar.AreaEntry(id="kitchen", name="Kitchen"),
            ar.AreaEntry(id="hall", name="Hall"),
        ]
        entries = [
            er.RegistryEntry(
                entity_id="sensor.explicit_battery",
                device_id="dev1",
                area_id="kitchen",  # overrides device area
                entity_category=None,
                original_device_class="battery",
            )
        ]
        states = [
            FakeState(
                "sensor.explicit_battery",
                "90",
                attributes={"device_class": "battery", "unit_of_measurement": "%"},
            )
        ]
        hass = FakeHass(
            states=states,
            entities=entries,
            devices=[dr.DeviceEntry(id="dev1", area_id="hall")],
            areas=areas,
            exposed={"sensor.explicit_battery"},
        )
        snap = _make_client(hass).registry()
        self.assertEqual(len(snap["appliances"]), 1)
        self.assertEqual(snap["appliances"][0]["area_id"], "kitchen")
        self.assertEqual(snap["appliances"][0]["area"], "Kitchen")
        self.assertEqual(snap["appliances"][0]["device_class"], "battery")

    async def test_registry_listeners_and_debounce(self) -> None:
        hass = FakeHass(states=[FakeState("light.a", "on")], exposed={"light.a"})
        client = _make_client(hass)
        ws = FakeWebSocket()
        client._ws = ws  # noqa: SLF001

        orig_debounce = channel.REGISTRY_DEBOUNCE_SECONDS
        channel.REGISTRY_DEBOUNCE_SECONDS = 0.02
        try:
            client._listen_for_changes()  # noqa: SLF001
            self.assertEqual(len(hass._exposed_listeners), 1)
            self.assertIn(er.EVENT_ENTITY_REGISTRY_UPDATED, hass.bus.listeners)
            self.assertIn(dr.EVENT_DEVICE_REGISTRY_UPDATED, hass.bus.listeners)
            self.assertIn(ar.EVENT_AREA_REGISTRY_UPDATED, hass.bus.listeners)
            self.assertIn(fr.EVENT_FLOOR_REGISTRY_UPDATED, hass.bus.listeners)

            # Burst across all 5 sources must debounce into a single registry send.
            hass._exposed_listeners[0]()
            hass.bus.fire(er.EVENT_ENTITY_REGISTRY_UPDATED)
            hass.bus.fire(dr.EVENT_DEVICE_REGISTRY_UPDATED)
            hass.bus.fire(ar.EVENT_AREA_REGISTRY_UPDATED)
            hass.bus.fire(fr.EVENT_FLOOR_REGISTRY_UPDATED)

            await asyncio.sleep(0.06)
            self.assertEqual(len(ws.sent), 1)
            self.assertEqual(ws.sent[0]["type"], "registry")
            client._stop_listening()  # noqa: SLF001
        finally:
            channel.REGISTRY_DEBOUNCE_SECONDS = orig_debounce


class TestGetState(unittest.IsolatedAsyncioTestCase):
    async def test_vacuum_battery_from_diagnostic_sensor_original_device_class(self) -> None:
        entries = [
            er.RegistryEntry(entity_id="vacuum.pylesos", device_id="dev1"),
            # Non-exposed diagnostic sensor with device_class=None and original_device_class="battery"
            er.RegistryEntry(
                entity_id="sensor.pylesos_battery",
                device_id="dev1",
                entity_category="diagnostic",
                device_class=None,
                original_device_class="battery",
            ),
        ]
        states = [
            FakeState("vacuum.pylesos", "docked", attributes={"battery_level": 12}),
            FakeState("sensor.pylesos_battery", "84.4"),
        ]
        hass = FakeHass(states=states, entities=entries, exposed={"vacuum.pylesos"})
        res = await _make_client(hass)._execute(  # noqa: SLF001
            {"id": "c1", "type": "get_state", "entity_id": "vacuum.pylesos"}
        )
        self.assertEqual(res, {"id": "c1", "ok": True, "state": "docked", "battery": 84})

    async def test_vacuum_battery_skips_disabled_sensor_and_uses_device_class_override(self) -> None:
        entries = [
            er.RegistryEntry(entity_id="vacuum.x20", device_id="dev1"),
            er.RegistryEntry(
                entity_id="sensor.x20_battery_disabled",
                device_id="dev1",
                disabled_by="user",
                original_device_class="battery",
            ),
            er.RegistryEntry(
                entity_id="binary_sensor.x20_charging",
                device_id="dev1",
                original_device_class="battery",
            ),
            er.RegistryEntry(
                entity_id="sensor.x20_battery_active",
                device_id="dev1",
                device_class="battery",
            ),
        ]
        states = [
            FakeState("vacuum.x20", "cleaning"),
            FakeState("sensor.x20_battery_disabled", "10"),
            FakeState("binary_sensor.x20_charging", "on"),
            FakeState("sensor.x20_battery_active", "67.6"),
        ]
        hass = FakeHass(states=states, entities=entries, exposed={"vacuum.x20"})
        res = await _make_client(hass)._execute(  # noqa: SLF001
            {"id": "c1", "type": "get_state", "entity_id": "vacuum.x20"}
        )
        self.assertEqual(res, {"id": "c1", "ok": True, "state": "cleaning", "battery": 68})

    async def test_vacuum_battery_fallback_to_battery_level_and_null_resilience(self) -> None:
        entries = [
            er.RegistryEntry(entity_id="vacuum.v1", device_id="dev1"),
            er.RegistryEntry(
                entity_id="sensor.v1_battery",
                device_id="dev1",
                original_device_class="battery",
            ),
            er.RegistryEntry(entity_id="vacuum.v2", device_id=None),
        ]
        states = [
            FakeState("vacuum.v1", "returning", attributes={"battery_level": 55.6}),
            FakeState("sensor.v1_battery", "unavailable"),
            FakeState("vacuum.v2", "error", attributes={"battery_level": True}),
            FakeState("vacuum.v3_nan", "idle", attributes={"battery_level": float("nan")}),
            FakeState("vacuum.v4_oob", "idle", attributes={"battery_level": 150}),
        ]
        hass = FakeHass(
            states=states,
            entities=entries,
            exposed={"vacuum.v1", "vacuum.v2", "vacuum.v3_nan", "vacuum.v4_oob"},
        )
        client = _make_client(hass)

        res1 = await client._execute({"id": "1", "type": "get_state", "entity_id": "vacuum.v1"})  # noqa: SLF001
        self.assertEqual(res1, {"id": "1", "ok": True, "state": "returning", "battery": 56})

        for idx, eid in enumerate(("vacuum.v2", "vacuum.v3_nan", "vacuum.v4_oob"), start=2):
            res = await client._execute({"id": str(idx), "type": "get_state", "entity_id": eid})  # noqa: SLF001
            expected_state = "error" if eid == "vacuum.v2" else "idle"
            self.assertEqual(res, {"id": str(idx), "ok": True, "state": expected_state, "battery": None})

    async def test_get_state_errors_and_existing_sensor_preserved(self) -> None:
        states = [
            FakeState("vacuum.unavail", "unavailable"),
            FakeState("vacuum.unk", "unknown"),
            FakeState("vacuum.hidden", "docked"),
            FakeState("sensor.temp", "23.5", attributes={"unit_of_measurement": "°C"}),
        ]
        hass = FakeHass(
            states=states,
            exposed={"vacuum.unavail", "vacuum.unk", "vacuum.missing", "sensor.temp"},
        )
        client = _make_client(hass)

        self.assertEqual(
            await client._execute({"id": "1", "type": "get_state", "entity_id": "vacuum.unavail"}),  # noqa: SLF001
            {"id": "1", "ok": False, "error": "unavailable"},
        )
        self.assertEqual(
            await client._execute({"id": "2", "type": "get_state", "entity_id": "vacuum.unk"}),  # noqa: SLF001
            {"id": "2", "ok": False, "error": "unavailable"},
        )
        self.assertEqual(
            await client._execute({"id": "3", "type": "get_state", "entity_id": "vacuum.missing"}),  # noqa: SLF001
            {"id": "3", "ok": False, "error": "unavailable"},
        )
        self.assertEqual(
            await client._execute({"id": "4", "type": "get_state", "entity_id": "vacuum.hidden"}),  # noqa: SLF001
            {"id": "4", "ok": False, "error": "not_exposed"},
        )
        self.assertEqual(
            await client._execute({"id": "5", "type": "get_state", "entity_id": "light.kitchen"}),  # noqa: SLF001
            {"id": "5", "ok": False, "error": "domain_not_allowed"},
        )
        self.assertEqual(
            await client._execute({"id": "6", "type": "get_state", "entity_id": "sensor.temp"}),  # noqa: SLF001
            {"id": "6", "ok": True, "state": "23.5", "unit": "°C"},
        )
        self.assertEqual(
            await client._execute({"id": "7", "type": "get_state", "entity_id": "vacuum"}),  # noqa: SLF001
            {"id": "7", "ok": False, "error": "domain_not_allowed"},
        )

    async def test_vacuum_battery_from_state_device_class_attribute_and_boundaries(self) -> None:
        entries = [
            er.RegistryEntry(entity_id="vacuum.x20", device_id="dev1"),
            er.RegistryEntry(entity_id="sensor.x20_bad_bat", device_id="dev1", original_device_class="battery"),
            er.RegistryEntry(entity_id="sensor.x20_attr_bat", device_id="dev1"),
        ]
        states = [
            FakeState("vacuum.x20", "docked"),
            FakeState("sensor.x20_bad_bat", "not-a-number"),
            FakeState("sensor.x20_attr_bat", "100", attributes={"device_class": "battery"}),
        ]
        hass = FakeHass(states=states, entities=entries, exposed={"vacuum.x20"})
        res = await _make_client(hass)._execute(  # noqa: SLF001
            {"id": "b1", "type": "get_state", "entity_id": "vacuum.x20"}
        )
        self.assertEqual(res, {"id": "b1", "ok": True, "state": "docked", "battery": 100})

        states[2].state = "0"
        res_zero = await _make_client(hass)._execute(  # noqa: SLF001
            {"id": "b2", "type": "get_state", "entity_id": "vacuum.x20"}
        )
        self.assertEqual(res_zero, {"id": "b2", "ok": True, "state": "docked", "battery": 0})


class TestCallService(unittest.IsolatedAsyncioTestCase):
    def _setup_vacuum_hass(
        self,
        *,
        features: int = int(
            VacuumEntityFeature.START
            | VacuumEntityFeature.PAUSE
            | VacuumEntityFeature.STOP
            | VacuumEntityFeature.RETURN_HOME
            | VacuumEntityFeature.LOCATE
            | VacuumEntityFeature.CLEAN_AREA
        ),
        state_val: str = "docked",
        area_mapping: dict[str, list[str]] | None = None,
    ) -> FakeHass:
        areas = [
            ar.AreaEntry(id="kitchen", name="Kitchen"),
            ar.AreaEntry(id="hall", name="Hall"),
            ar.AreaEntry(id="bedroom", name="Bedroom"),
        ]
        mapping = (
            {"kitchen": ["16"], "hall": ["17"], "bedroom": [], "ghost": ["99"]}
            if area_mapping is None
            else area_mapping
        )
        entries = [
            er.RegistryEntry(
                entity_id="vacuum.x20",
                options={"vacuum": {"area_mapping": mapping}},
            )
        ]
        states = [
            FakeState("vacuum.x20", state_val, attributes={"supported_features": features}),
            FakeState("light.kitchen", "off", attributes={"supported_color_modes": [ColorMode.RGB]}),
            FakeState("light.living", "on", attributes={"supported_color_modes": [ColorMode.RGB]}),
        ]
        return FakeHass(
            states=states,
            entities=entries,
            areas=areas,
            exposed={"vacuum.x20", "light.kitchen", "light.living"},
        )

    async def test_per_domain_service_allowlist(self) -> None:
        hass = self._setup_vacuum_hass()
        client = _make_client(hass)

        for forbidden in ("turn_on", "turn_off", "start_pause", "send_command", "set_fan_speed", "clean_spot"):
            res = await client._execute(  # noqa: SLF001
                {
                    "id": forbidden,
                    "type": "call_service",
                    "domain": "vacuum",
                    "service": forbidden,
                    "entity_id": "vacuum.x20",
                }
            )
            self.assertEqual(res, {"id": forbidden, "ok": False, "error": "service_not_allowed"})

        res_light = await client._execute(  # noqa: SLF001
            {
                "id": "l1",
                "type": "call_service",
                "domain": "light",
                "service": "start",
                "entity_id": "light.kitchen",
            }
        )
        self.assertEqual(res_light, {"id": "l1", "ok": False, "error": "service_not_allowed"})
        self.assertEqual(hass.services.calls, [])

    async def test_vacuum_basic_services_drop_data_and_error_state_passes_through(self) -> None:
        hass = self._setup_vacuum_hass(state_val="error")
        client = _make_client(hass)

        for svc in ("start", "pause", "stop", "return_to_base", "locate"):
            res = await client._execute(  # noqa: SLF001
                {
                    "id": svc,
                    "type": "call_service",
                    "domain": "vacuum",
                    "service": svc,
                    "entity_id": "vacuum.x20",
                    "data": {"extra": "ignored"},
                }
            )
            self.assertEqual(res, {"id": svc, "ok": True, "state": "error"})

        self.assertEqual(
            hass.services.calls,
            [
                ("vacuum", svc, {"entity_id": "vacuum.x20"}, True)
                for svc in ("start", "pause", "stop", "return_to_base", "locate")
            ],
        )

    async def test_vacuum_clean_area_success_strips_extra_data(self) -> None:
        hass = self._setup_vacuum_hass()
        client = _make_client(hass)

        res = await client._execute(  # noqa: SLF001
            {
                "id": "ca1",
                "type": "call_service",
                "domain": "vacuum",
                "service": "clean_area",
                "entity_id": "vacuum.x20",
                "data": {"cleaning_area_id": ["kitchen", "hall"], "unexpected": 123},
            }
        )
        self.assertEqual(res, {"id": "ca1", "ok": True, "state": "docked"})
        self.assertEqual(
            hass.services.calls,
            [("vacuum", "clean_area", {"entity_id": "vacuum.x20", "cleaning_area_id": ["kitchen", "hall"]}, True)],
        )

    async def test_vacuum_prevalidation_errors_never_call_ha(self) -> None:
        # 1. unsupported_feature (also precedes invalid_data)
        hass_no_clean = self._setup_vacuum_hass(features=int(VacuumEntityFeature.START))
        res_uf = await _make_client(hass_no_clean)._execute(  # noqa: SLF001
            {
                "id": "uf",
                "type": "call_service",
                "domain": "vacuum",
                "service": "clean_area",
                "entity_id": "vacuum.x20",
            }
        )
        self.assertEqual(res_uf, {"id": "uf", "ok": False, "error": "unsupported_feature"})
        self.assertEqual(hass_no_clean.services.calls, [])

        # 1b. negative supported_features (-1, -2) -> unsupported_feature and empty capabilities
        for neg_features in (-1, -2):
            hass_neg = self._setup_vacuum_hass(features=neg_features)
            neg_client = _make_client(hass_neg)
            self.assertEqual(neg_client.registry()["appliances"][0]["capabilities"], [])
            res_neg = await neg_client._execute(  # noqa: SLF001
                {
                    "id": f"neg_{neg_features}",
                    "type": "call_service",
                    "domain": "vacuum",
                    "service": "start",
                    "entity_id": "vacuum.x20",
                }
            )
            self.assertEqual(
                res_neg,
                {"id": f"neg_{neg_features}", "ok": False, "error": "unsupported_feature"},
            )
            self.assertEqual(hass_neg.services.calls, [])

        # 2. invalid_data variants
        hass = self._setup_vacuum_hass()
        client = _make_client(hass)
        for bad_payload in (
            None,
            "kitchen",
            {},
            {"cleaning_area_id": []},
            {"cleaning_area_id": "kitchen"},
            {"cleaning_area_id": [""]},
            {"cleaning_area_id": ["  "]},
            {"cleaning_area_id": ["kitchen", 123]},
        ):
            res = await client._execute(  # noqa: SLF001
                {
                    "id": "bad",
                    "type": "call_service",
                    "domain": "vacuum",
                    "service": "clean_area",
                    "entity_id": "vacuum.x20",
                    "data": bad_payload,
                }
            )
            self.assertEqual(res, {"id": "bad", "ok": False, "error": "invalid_data"}, f"payload={bad_payload!r}")
        self.assertEqual(hass.services.calls, [])

        # 3. area_mapping_empty (empty mapping / only empty segments / only deleted areas)
        hass_empty = self._setup_vacuum_hass(area_mapping={"bedroom": [], "ghost": ["99"]})
        res_empty = await _make_client(hass_empty)._execute(  # noqa: SLF001
            {
                "id": "empty",
                "type": "call_service",
                "domain": "vacuum",
                "service": "clean_area",
                "entity_id": "vacuum.x20",
                "data": {"cleaning_area_id": ["kitchen"]},
            }
        )
        self.assertEqual(res_empty, {"id": "empty", "ok": False, "error": "area_mapping_empty"})
        self.assertEqual(hass_empty.services.calls, [])

        # 4. invalid_area all-or-nothing (partial valid + invalid -> no HA call)
        res_inv = await client._execute(  # noqa: SLF001
            {
                "id": "inv",
                "type": "call_service",
                "domain": "vacuum",
                "service": "clean_area",
                "entity_id": "vacuum.x20",
                "data": {"cleaning_area_id": ["kitchen", "bedroom", "ghost", "unknown_room"]},
            }
        )
        self.assertEqual(
            res_inv,
            {
                "id": "inv",
                "ok": False,
                "error": "invalid_area",
                "invalid_area_ids": ["bedroom", "ghost", "unknown_room"],
            },
        )
        self.assertEqual(hass.services.calls, [])

    async def test_only_if_on_and_timeout_and_service_failed(self) -> None:
        hass = self._setup_vacuum_hass()
        client = _make_client(hass)

        # only_if_on on off light -> skipped
        res_skip = await client._execute(  # noqa: SLF001
            {
                "id": "s1",
                "type": "call_service",
                "domain": "light",
                "service": "turn_on",
                "entity_id": "light.kitchen",
                "only_if_on": True,
                "data": {"rgb_color": [255, 128, 0]},
            }
        )
        self.assertEqual(res_skip, {"id": "s1", "ok": True, "skipped": True})

        # only_if_on on on light -> executes with filtered light data
        res_on = await client._execute(  # noqa: SLF001
            {
                "id": "s2",
                "type": "call_service",
                "domain": "light",
                "service": "turn_on",
                "entity_id": "light.living",
                "only_if_on": True,
                "data": {"rgb_color": [255, 128, 0], "ignored": True},
            }
        )
        self.assertEqual(res_on, {"id": "s2", "ok": True, "state": "on"})
        self.assertEqual(
            hass.services.calls[-1],
            ("light", "turn_on", {"entity_id": "light.living", "rgb_color": [255, 128, 0]}, True),
        )

        # only_if_on on vacuum must execute rather than silently skip
        hass_docked = self._setup_vacuum_hass(state_val="docked")
        res_vac_docked = await _make_client(hass_docked)._execute(  # noqa: SLF001
            {
                "id": "v_docked",
                "type": "call_service",
                "domain": "vacuum",
                "service": "start",
                "entity_id": "vacuum.x20",
                "only_if_on": True,
            }
        )
        self.assertEqual(res_vac_docked, {"id": "v_docked", "ok": True, "state": "docked"})
        self.assertEqual(hass_docked.services.calls, [("vacuum", "start", {"entity_id": "vacuum.x20"}, True)])

        hass_cleaning = self._setup_vacuum_hass(state_val="cleaning")
        res_vac_cleaning = await _make_client(hass_cleaning)._execute(  # noqa: SLF001
            {
                "id": "v_cleaning",
                "type": "call_service",
                "domain": "vacuum",
                "service": "stop",
                "entity_id": "vacuum.x20",
                "only_if_on": True,
            }
        )
        self.assertEqual(res_vac_cleaning, {"id": "v_cleaning", "ok": True, "state": "cleaning"})
        self.assertEqual(hass_cleaning.services.calls, [("vacuum", "stop", {"entity_id": "vacuum.x20"}, True)])

        hass_unavail = self._setup_vacuum_hass(state_val="unavailable")
        res_vac_unavail = await _make_client(hass_unavail)._execute(  # noqa: SLF001
            {
                "id": "v_unavail",
                "type": "call_service",
                "domain": "vacuum",
                "service": "stop",
                "entity_id": "vacuum.x20",
                "only_if_on": True,
            }
        )
        self.assertEqual(res_vac_unavail, {"id": "v_unavail", "ok": False, "error": "unavailable"})
        self.assertEqual(hass_unavail.services.calls, [])

        # Timeout handling
        orig_timeout = channel.SERVICE_TIMEOUT_SECONDS
        channel.SERVICE_TIMEOUT_SECONDS = 0.01

        async def _slow(*_: Any) -> None:
            await asyncio.sleep(0.2)

        hass.services.side_effect = _slow
        try:
            res_to = await client._execute(  # noqa: SLF001
                {
                    "id": "to",
                    "type": "call_service",
                    "domain": "vacuum",
                    "service": "start",
                    "entity_id": "vacuum.x20",
                }
            )
            self.assertEqual(res_to, {"id": "to", "ok": False, "error": "timeout"})
        finally:
            channel.SERVICE_TIMEOUT_SECONDS = orig_timeout

        # Generic exception -> service_failed
        def _boom(*_: Any) -> None:
            raise RuntimeError("device offline")

        hass.services.side_effect = _boom
        res_fail = await client._execute(  # noqa: SLF001
            {
                "id": "fail",
                "type": "call_service",
                "domain": "vacuum",
                "service": "stop",
                "entity_id": "vacuum.x20",
            }
        )
        self.assertEqual(res_fail, {"id": "fail", "ok": False, "error": "service_failed"})

    async def test_call_service_common_guards(self) -> None:
        features = int(VacuumEntityFeature.START | VacuumEntityFeature.CLEAN_AREA)
        states = [
            FakeState("vacuum.hidden", "docked", attributes={"supported_features": features}),
            FakeState("vacuum.unavail", "unavailable", attributes={"supported_features": features}),
            FakeState("vacuum.unk", "unknown", attributes={"supported_features": features}),
            FakeState("vacuum.no_entry", "docked", attributes={"supported_features": features}),
            FakeState("lock.front", "locked"),
        ]
        hass = FakeHass(
            states=states,
            exposed={"vacuum.unavail", "vacuum.unk", "vacuum.missing", "vacuum.no_entry", "lock.front"},
        )
        client = _make_client(hass)

        self.assertEqual(
            await client._execute({"id": "u1", "type": "ping"}),  # noqa: SLF001
            {"id": "u1", "ok": False, "error": "unknown_command"},
        )
        self.assertEqual(
            await client._execute(  # noqa: SLF001
                {"id": "d1", "type": "call_service", "domain": "lock", "service": "lock", "entity_id": "lock.front"}
            ),
            {"id": "d1", "ok": False, "error": "domain_not_allowed"},
        )
        self.assertEqual(
            await client._execute(  # noqa: SLF001
                {"id": "d2", "type": "call_service", "domain": "vacuum", "service": "start", "entity_id": "light.x"}
            ),
            {"id": "d2", "ok": False, "error": "domain_not_allowed"},
        )
        self.assertEqual(
            await client._execute(  # noqa: SLF001
                {"id": "n1", "type": "call_service", "domain": "vacuum", "service": "start", "entity_id": "vacuum.hidden"}
            ),
            {"id": "n1", "ok": False, "error": "not_exposed"},
        )
        for eid in ("vacuum.unavail", "vacuum.unk", "vacuum.missing"):
            self.assertEqual(
                await client._execute(  # noqa: SLF001
                    {"id": eid, "type": "call_service", "domain": "vacuum", "service": "start", "entity_id": eid}
                ),
                {"id": eid, "ok": False, "error": "unavailable"},
            )
        self.assertEqual(
            await client._execute(  # noqa: SLF001
                {
                    "id": "no_entry",
                    "type": "call_service",
                    "domain": "vacuum",
                    "service": "clean_area",
                    "entity_id": "vacuum.no_entry",
                    "data": {"cleaning_area_id": ["kitchen"]},
                }
            ),
            {"id": "no_entry", "ok": False, "error": "area_mapping_empty"},
        )
        self.assertEqual(hass.services.calls, [])


class TestLiveStates(unittest.IsolatedAsyncioTestCase):
    """ADR-0036 contract §1: features, brightness, battery and `states`."""

    def setUp(self) -> None:
        self._debounce = channel.STATES_DEBOUNCE_SECONDS
        channel.STATES_DEBOUNCE_SECONDS = 0.02

    def tearDown(self) -> None:
        channel.STATES_DEBOUNCE_SECONDS = self._debounce

    def _hass(self) -> FakeHass:
        return FakeHass(
            states=[
                FakeState("light.lamp", "off", attributes={"supported_color_modes": [ColorMode.RGB]}),
                FakeState("light.dim", "off", attributes={"supported_color_modes": ["brightness"]}),
                FakeState("light.plain", "off", attributes={"supported_color_modes": ["onoff"]}),
                FakeState("light.hidden", "off"),
                FakeState("vacuum.x20", "docked"),
                FakeState("sensor.x20_battery", "100"),
            ],
            entities=[
                er.RegistryEntry("vacuum.x20", device_id="d1"),
                er.RegistryEntry("sensor.x20_battery", device_id="d1", entity_category="diagnostic",
                                 original_device_class="battery"),
            ],
            exposed={"light.lamp", "light.dim", "light.plain", "vacuum.x20"},
        )

    def _change(self, hass: FakeHass, entity_id: str, state: str | None, **attributes: Any) -> None:
        if state is None:
            hass.states._states.pop(entity_id)  # noqa: SLF001
        else:
            hass.states._states[entity_id] = FakeState(entity_id, state, attributes=attributes)  # noqa: SLF001
        for listener in list(hass.bus.listeners.get("state_changed", [])):
            listener(types.SimpleNamespace(data={"entity_id": entity_id}))

    async def _connected(self, hass: FakeHass) -> tuple[ChannelClient, FakeWebSocket]:
        client = _make_client(hass)
        ws = FakeWebSocket()
        client._ws = ws  # type: ignore[assignment]  # noqa: SLF001
        client._listen_for_changes()  # noqa: SLF001
        await client._send_registry()  # noqa: SLF001
        return client, ws

    def test_registry_tells_features_brightness_and_battery(self) -> None:
        payload = _make_client(self._hass()).registry()
        self.assertEqual(payload["features"], ["states", "climate", "strip"])
        items = {a["entity_id"]: a for a in payload["appliances"]}
        self.assertTrue(items["light.lamp"]["brightness"])
        self.assertTrue(items["light.dim"]["brightness"])
        self.assertFalse(items["light.plain"]["brightness"])
        self.assertEqual(items["vacuum.x20"]["battery"], 100)
        self.assertNotIn("sensor.x20_battery", items)

    async def test_changes_go_out_together_with_the_last_value(self) -> None:
        hass = self._hass()
        _, ws = await self._connected(hass)
        self._change(hass, "light.lamp", "on")
        self._change(hass, "light.lamp", "off")
        self._change(hass, "light.lamp", "on")
        self._change(hass, "light.dim", "on")
        await asyncio.sleep(0.06)
        self.assertEqual(ws.sent[1:], [{"type": "states", "states": [
            {"entity_id": "light.dim", "state": "on"},
            {"entity_id": "light.lamp", "state": "on"},
        ]}])

    async def test_steady_changes_do_not_push_the_send_back(self) -> None:
        hass = self._hass()
        _, ws = await self._connected(hass)
        for i in range(12):
            self._change(hass, "sensor.x20_battery", str(99 - i))
            await asyncio.sleep(0.01)
        self.assertGreater(len(ws.sent), 1)

    async def test_silent_cases(self) -> None:
        hass = self._hass()
        _, ws = await self._connected(hass)
        self._change(hass, "light.lamp", "off", brightness=10)  # attributes only
        self._change(hass, "light.dim", "on")
        self._change(hass, "light.dim", "off")  # and back
        self._change(hass, "light.hidden", "on")  # not exposed
        self._change(hass, "sensor.unrelated", "5")
        await asyncio.sleep(0.06)
        self.assertEqual(len(ws.sent), 1)

    async def test_battery_sensor_speaks_for_its_vacuum(self) -> None:
        hass = self._hass()
        _, ws = await self._connected(hass)
        self._change(hass, "sensor.x20_battery", "97")
        await asyncio.sleep(0.06)
        self.assertEqual(ws.sent[1:], [{"type": "states", "states": [
            {"entity_id": "vacuum.x20", "state": "docked", "battery": 97},
        ]}])

    async def test_vanished_entity_is_unavailable(self) -> None:
        hass = self._hass()
        _, ws = await self._connected(hass)
        self._change(hass, "light.lamp", None)
        await asyncio.sleep(0.06)
        self.assertEqual(ws.sent[1]["states"], [{"entity_id": "light.lamp", "state": "unavailable"}])

    async def test_nothing_before_the_registry_or_after_the_channel(self) -> None:
        hass = self._hass()
        client = _make_client(hass)
        ws = FakeWebSocket()
        client._ws = ws  # type: ignore[assignment]  # noqa: SLF001
        client._listen_for_changes()  # noqa: SLF001
        self._change(hass, "light.lamp", "on")
        await asyncio.sleep(0.06)
        self.assertEqual(ws.sent, [])
        await client._send_registry()  # noqa: SLF001
        self._change(hass, "light.lamp", "off")
        client._stop_listening()  # noqa: SLF001
        await asyncio.sleep(0.06)
        self.assertEqual(len(ws.sent), 1)
        self.assertEqual(hass.bus.listeners["state_changed"], [])

    async def test_change_during_the_registry_send_is_not_lost(self) -> None:
        hass = self._hass()
        test = self

        class SlowSocket(FakeWebSocket):
            async def send_json(self, data: dict[str, Any]) -> None:
                if data["type"] == "registry":
                    test._change(hass, "light.lamp", "on")
                await super().send_json(data)

        client = _make_client(hass)
        ws = SlowSocket()
        client._ws = ws  # type: ignore[assignment]  # noqa: SLF001
        client._listen_for_changes()  # noqa: SLF001
        await client._send_registry()  # noqa: SLF001
        await asyncio.sleep(0.06)
        self.assertEqual(ws.sent[1]["states"], [{"entity_id": "light.lamp", "state": "on"}])


class TestClimate(unittest.IsolatedAsyncioTestCase):
    """ADR-0037 contract §1: air conditioners, their parts, states and services."""

    ALL = 1 | 128 | 256  # target temperature, turn off, turn on

    def _hass(self, **more: Any) -> FakeHass:
        attrs = {
            "hvac_modes": ["off", "heat", "dry", "cool", "fan_only", "heat_cool"], "supported_features": self.ALL,
            "min_temp": 16, "max_temp": 30, "target_temp_step": 1, "temperature": 22, "current_temperature": 24.5,
            **more,
        }
        parts = [("switch.ac_jet", "Jet mode"), ("switch.ac_ion", "Living AC Ionizer"), ("light.ac_screen", None)]
        return FakeHass(
            states=[
                FakeState("climate.ac", "off", name="Living AC", attributes=attrs),
                FakeState("climate.radiator", "heat", attributes={"hvac_modes": ["off", "heat"], "supported_features": 1}),
                FakeState("climate.broken", "off", attributes={"hvac_modes": None}),
                *(FakeState(e, "off", name=f"Living AC {n or 'screen'}") for e, n in parts),
                FakeState("sensor.ac_temp", "24", attributes={"device_class": "temperature"}),
                FakeState("switch.coffee", "off"),
            ],
            entities=[
                er.RegistryEntry("climate.ac", device_id="dev"), er.RegistryEntry("climate.radiator", device_id="other"),
                *(er.RegistryEntry(e, device_id="dev", original_name=n) for e, n in parts),
                er.RegistryEntry("sensor.ac_temp", device_id="dev", original_name="Room temperature"), er.RegistryEntry("switch.coffee", device_id="other"),
            ],
            devices=[dr.DeviceEntry("dev", "living", name="Living AC"), dr.DeviceEntry("other")],
            areas=[ar.AreaEntry("living", "Living room")],
            exposed={"climate.ac", "climate.radiator", "climate.broken", "switch.coffee", "sensor.ac_temp", *(e for e, _ in parts)},
        )

    def _items(self, hass: FakeHass) -> dict[str, dict[str, Any]]:
        return {i["entity_id"]: i for i in _make_client(hass).registry()["appliances"]}

    async def _call(self, hass: FakeHass, service: str, entity_id: str = "climate.ac", **data: Any) -> dict[str, Any]:
        result = await _make_client(hass)._execute({
            "id": "1", "type": "call_service", "domain": "climate", "service": service, "entity_id": entity_id, "data": data,
        })
        result.pop("id")
        return result

    def test_registry(self) -> None:
        items = self._items(self._hass())
        self.assertEqual(items["climate.ac"], {
            "entity_id": "climate.ac", "name": "Living AC", "aliases": [], "area_id": "living", "area": "Living room",
            "floor": "", "state": "off", "modes": ["heat", "dry", "cool", "fan_only", "heat_cool"], "turn_on": True,
            "min_temp": 16.0, "max_temp": 30.0, "temp_step": 1.0, "target_temp": 22.0, "current_temp": 24.5,
        })
        self.assertNotIn("climate.radiator", items)
        self.assertNotIn("climate.broken", items)
        self.assertEqual(
            {e: (i["parent"], i["part_name"]) for e, i in items.items() if "parent" in i},
            {"switch.ac_jet": ("climate.ac", "Jet mode"), "switch.ac_ion": ("climate.ac", "Ionizer"),
             "light.ac_screen": ("climate.ac", "Living AC screen"), "sensor.ac_temp": ("climate.ac", "Room temperature")},
        )

    def test_only_the_room_thermometer_is_a_part(self) -> None:
        hass = self._hass()
        for entity_id, name, kind in (
            ("sensor.ac_out", "Outdoor temperature", "temperature"), ("sensor.ac_hum", "Humidity", "humidity"),
            ("sensor.ac_street", "Температура на улице", "temperature"),
        ):
            hass.states._states[entity_id] = FakeState(entity_id, "5", name=name, attributes={"device_class": kind})
            hass._entities._entries[entity_id] = er.RegistryEntry(entity_id, device_id="dev", original_name=name)
            hass._exposed.add(entity_id)
        # A thermometer of another device, in the same room.
        hass.states._states["sensor.own"] = FakeState("sensor.own", "21", attributes={"device_class": "temperature"})
        hass._entities._entries["sensor.own"] = er.RegistryEntry("sensor.own", device_id="other")
        hass._exposed.add("sensor.own")
        items = self._items(hass)
        for entity_id in ("sensor.ac_out", "sensor.ac_hum", "sensor.ac_street", "sensor.own"):
            self.assertNotIn("parent", items[entity_id], entity_id)
        self.assertEqual(items["sensor.ac_temp"]["parent"], "climate.ac")

    def test_odd_values(self) -> None:
        ac = self._items(self._hass(temperature=float("nan"), current_temperature="24", target_temp_step=None,
                                    supported_features=1))["climate.ac"]
        self.assertEqual((ac["target_temp"], ac["current_temp"], ac["temp_step"], ac["turn_on"]), (None, None, 1.0, False))
        # Two temperatures at once (heat_cool) are not one.
        self.assertIsNone(self._items(self._hass(supported_features=2))["climate.ac"]["target_temp"])

    def test_who_is_left_out(self) -> None:
        hass = self._hass()
        hass.config.units.temperature_unit = "°F"
        items = self._items(hass)
        self.assertNotIn("climate.ac", items)
        self.assertNotIn("parent", items["switch.ac_jet"])
        # Two air conditioners on one device: nobody knows whose switch it is.
        hass = self._hass()
        hass.states._states["climate.two"] = FakeState("climate.two", "off", attributes={"hvac_modes": ["cool"]})
        hass._entities._entries["climate.two"] = er.RegistryEntry("climate.two", device_id="dev")
        hass._exposed.add("climate.two")
        self.assertNotIn("parent", self._items(hass)["switch.ac_jet"])
        # An air conditioner that is not exposed keeps nothing from its switches.
        hass = self._hass()
        hass._exposed.discard("climate.ac")
        self.assertNotIn("parent", self._items(hass)["switch.ac_jet"])

    async def test_services(self) -> None:
        for service, data, called in (
            ("turn_on", {"hvac_mode": "heat"}, ("turn_on", {})),
            ("turn_off", {}, ("turn_off", {})),
            ("set_hvac_mode", {"hvac_mode": "heat", "x": 1}, ("set_hvac_mode", {"hvac_mode": "heat"})),
            ("set_temperature", {"temperature": 30, "hvac_mode": "heat"}, ("set_temperature", {"temperature": 30.0})),
        ):
            hass = self._hass()

            def remote(*_: Any, hass: FakeHass = hass) -> None:
                hass.states.get("climate.ac").state = "cool"
                hass.states.get("climate.ac").attributes["temperature"] = 19

            hass.services.side_effect = remote
            result = await self._call(hass, service, **data)
            self.assertEqual(result, {"ok": True, "state": "cool", "target_temp": 19.0, "current_temp": 24.5})
            self.assertEqual(hass.services.calls, [("climate", called[0], {"entity_id": "climate.ac", **called[1]}, True)])

    async def test_refusals_never_reach_home_assistant(self) -> None:
        for features, service, data, error in (
            (1, "turn_on", {}, "unsupported_feature"),
            (self.ALL, "set_hvac_mode", {"hvac_mode": "off"}, "invalid_data"),
            (self.ALL, "set_hvac_mode", {"hvac_mode": ["cool"]}, "invalid_data"),
            (self.ALL, "set_hvac_mode", {}, "invalid_data"),
            (self.ALL, "set_temperature", {"temperature": 31}, "invalid_data"),
            (self.ALL, "set_temperature", {"temperature": 15.9}, "invalid_data"),
            (self.ALL, "set_temperature", {"temperature": "22"}, "invalid_data"),
            (self.ALL, "set_temperature", {"temperature": True}, "invalid_data"),
            (256, "set_temperature", {"temperature": 22}, "invalid_data"),
            (self.ALL, "set_fan_mode", {}, "service_not_allowed"),
        ):
            hass = self._hass(supported_features=features)
            self.assertEqual(await self._call(hass, service, **data), {"ok": False, "error": error}, (service, data))
            self.assertEqual(hass.services.calls, [])
        hass = self._hass()
        self.assertEqual((await self._call(hass, "turn_off", "climate.radiator"))["error"], "unsupported_feature")
        # Without TURN_OFF the mode "off" does it; without that nothing does.
        hass = self._hass(supported_features=1)
        self.assertTrue((await self._call(hass, "turn_off"))["ok"])
        self.assertEqual(hass.services.calls[0][1:3], ("set_hvac_mode", {"entity_id": "climate.ac", "hvac_mode": "off"}))
        hass = self._hass(supported_features=1, hvac_modes=["cool"])
        self.assertEqual((await self._call(hass, "turn_off"))["error"], "unsupported_feature")

    async def test_states_and_late_abilities(self) -> None:
        hass = self._hass()
        client = _make_client(hass)
        ws = client._ws = FakeWebSocket()
        original = channel.STATES_DEBOUNCE_SECONDS, channel.REGISTRY_DEBOUNCE_SECONDS
        # States go first, as with the real delays.
        channel.STATES_DEBOUNCE_SECONDS, channel.REGISTRY_DEBOUNCE_SECONDS = 0.01, 0.03

        async def change(entity_id: str, state: str | None = None, **attrs: Any) -> list[dict[str, Any]]:
            ws.sent.clear()
            entity = hass.states.get(entity_id)
            entity.state = state or entity.state
            entity.attributes = {**entity.attributes, **attrs}
            client._state_changed(types.SimpleNamespace(data={"entity_id": entity_id}))
            await asyncio.sleep(0.1)
            return list(ws.sent)

        try:
            await client._send_registry()
            # The remote control: the temperature alone is a change.
            self.assertEqual(await change("climate.ac", temperature=25), [{"type": "states", "states": [
                {"entity_id": "climate.ac", "state": "off", "target_temp": 25.0, "current_temp": 24.5}]}])
            self.assertEqual(await change("climate.ac", fan_mode="low"), [])
            sent = await change("climate.ac", "heat", min_temp=18)
            self.assertEqual(sorted(m["type"] for m in sent), ["registry", "states"])
            registry = next(m for m in sent if m["type"] == "registry")
            self.assertEqual(next(i for i in registry["appliances"] if i["entity_id"] == "climate.ac")["min_temp"], 18.0)
            # Offline keeps what it can do.
            sent = await change("climate.ac", "unavailable", hvac_modes=[])
            self.assertEqual([m["type"] for m in sent], ["states"])
            self.assertEqual(await change("climate.radiator", "off"), [])
            # It tells its modes only after Home Assistant has started.
            sent = await change("climate.broken", hvac_modes=["cool"])
            self.assertEqual([m["type"] for m in sent], ["registry"])
            self.assertIn("climate.broken", [i["entity_id"] for i in sent[0]["appliances"]])
        finally:
            channel.STATES_DEBOUNCE_SECONDS, channel.REGISTRY_DEBOUNCE_SECONDS = original
            client._stop_listening()


if __name__ == "__main__":
    unittest.main()
