"""Unit tests for AI Appliances room-links wizard in config_flow, reauth, and options_flow (ADR-0027 §4, Issue #351)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
import json
from pathlib import Path
import sys
import types
from typing import Any
import unittest


def _install_stubs() -> None:
    """Install or augment minimal HA, voluptuous, and aiohttp stubs when running outside HA."""
    root_dir = Path(__file__).resolve().parents[1]
    tests_dir = Path(__file__).resolve().parent
    for path_str in (str(root_dir), str(tests_dir)):
        if path_str not in sys.path:
            sys.path.insert(0, path_str)

    # Reuse base HA stubs from test_channel so both test suites share consistent
    # registry/channel stubs regardless of execution order.
    import test_channel  # noqa: PLC0415

    test_channel._install_ha_stubs()  # noqa: SLF001

    # voluptuous stub
    if "voluptuous" not in sys.modules:
        vol_mod = types.ModuleType("voluptuous")

        class Marker:
            def __init__(self, schema: Any, default: Any = None) -> None:
                self.schema = schema
                self.default = default

            def __hash__(self) -> int:
                return hash((type(self).__name__, self.schema))

            def __eq__(self, other: object) -> bool:
                return isinstance(other, Marker) and type(self) is type(other) and self.schema == other.schema

        class Required(Marker):
            pass

        class Optional(Marker):
            pass

        class Schema:
            def __init__(self, schema: dict[Any, Any]) -> None:
                self.schema = schema

        vol_mod.Marker = Marker
        vol_mod.Required = Required
        vol_mod.Optional = Optional
        vol_mod.Schema = Schema
        sys.modules["voluptuous"] = vol_mod

    # aiohttp stub (augment if test_channel installed a subset)
    aiohttp_mod = sys.modules.get("aiohttp")
    if aiohttp_mod is None:
        aiohttp_mod = types.ModuleType("aiohttp")
        sys.modules["aiohttp"] = aiohttp_mod
    if not hasattr(aiohttp_mod, "ClientError"):
        class ClientError(Exception):
            pass

        aiohttp_mod.ClientError = ClientError

    def _ensure_pkg(name: str) -> types.ModuleType:
        mod = sys.modules.get(name)
        if mod is None:
            mod = types.ModuleType(name)
            mod.__path__ = []  # type: ignore[attr-defined]
            sys.modules[name] = mod
        return mod

    ha = _ensure_pkg("homeassistant")
    ha_components = _ensure_pkg("homeassistant.components")
    ha_helpers = _ensure_pkg("homeassistant.helpers")
    ha.components = ha_components
    ha.helpers = ha_helpers

    # homeassistant.components.vacuum (imported by const.py)
    if "homeassistant.components.vacuum" not in sys.modules:
        from enum import IntFlag

        vac_mod = types.ModuleType("homeassistant.components.vacuum")

        class VacuumEntityFeature(IntFlag):
            PAUSE = 4
            STOP = 8
            RETURN_HOME = 16
            LOCATE = 512
            STATE = 4096
            START = 8192
            CLEAN_AREA = 16384

        vac_mod.VacuumEntityFeature = VacuumEntityFeature
        sys.modules["homeassistant.components.vacuum"] = vac_mod
        ha_components.vacuum = vac_mod

    # homeassistant.core
    core = sys.modules.get("homeassistant.core")
    if core is None:
        core = types.ModuleType("homeassistant.core")
        sys.modules["homeassistant.core"] = core
    if not hasattr(core, "HomeAssistant"):
        class HomeAssistant:
            pass

        core.HomeAssistant = HomeAssistant
    if not hasattr(core, "callback"):
        core.callback = lambda func: func

    # homeassistant.config_entries
    ce = sys.modules.get("homeassistant.config_entries")
    if ce is None:
        ce = types.ModuleType("homeassistant.config_entries")
        sys.modules["homeassistant.config_entries"] = ce
    if not hasattr(ce, "ConfigEntry"):
        class ConfigEntry:
            def __init__(
                self,
                *,
                entry_id: str = "entry-1",
                data: dict[str, Any] | None = None,
                options: dict[str, Any] | None = None,
            ) -> None:
                self.entry_id = entry_id
                self.data = data or {}
                self.options = options or {}

        ce.ConfigEntry = ConfigEntry
    if not hasattr(ce, "SOURCE_REAUTH"):
        ce.SOURCE_REAUTH = "reauth"
    if not hasattr(ce, "ConfigFlowResult"):
        ce.ConfigFlowResult = dict[str, Any]
    if not hasattr(ce, "OptionsFlowWithReload"):
        class OptionsFlowWithReload:
            hass: Any = None
            config_entry: Any = None

            def async_show_menu(
                self,
                *,
                step_id: str,
                menu_options: list[str] | dict[str, str],
                description_placeholders: dict[str, str] | None = None,
            ) -> dict[str, Any]:
                return {
                    "type": "menu",
                    "step_id": step_id,
                    "menu_options": menu_options,
                    "description_placeholders": description_placeholders,
                }

            def async_show_form(
                self,
                *,
                step_id: str,
                data_schema: Any = None,
                errors: dict[str, str] | None = None,
                description_placeholders: dict[str, str] | None = None,
            ) -> dict[str, Any]:
                return {
                    "type": "form",
                    "step_id": step_id,
                    "data_schema": data_schema,
                    "errors": errors or {},
                    "description_placeholders": description_placeholders,
                }

            def async_create_entry(
                self,
                *,
                title: str = "",
                data: dict[str, Any] | None = None,
            ) -> dict[str, Any]:
                return {
                    "type": "create_entry",
                    "title": title,
                    "data": data if data is not None else {},
                }

            def async_abort(self, *, reason: str) -> dict[str, Any]:
                return {"type": "abort", "reason": reason}

        ce.OptionsFlowWithReload = OptionsFlowWithReload

    # homeassistant.helpers.area_registry
    if "homeassistant.helpers.area_registry" not in sys.modules:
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
                self._areas = {a.id: a for a in (areas or [])}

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
    if "homeassistant.helpers.floor_registry" not in sys.modules:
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
                self._floors = {f.floor_id: f for f in (floors or [])}

            def async_list_floors(self) -> list[FloorEntry]:
                return list(self._floors.values())

            def async_get_floor(self, floor_id: str) -> FloorEntry | None:
                return self._floors.get(floor_id)

        fr.FloorEntry = FloorEntry
        fr.FloorRegistry = FloorRegistry
        fr.async_get = lambda hass: hass._floors
        sys.modules["homeassistant.helpers.floor_registry"] = fr
        ha_helpers.floor_registry = fr

    # homeassistant.helpers.aiohttp_client
    aio_client = sys.modules.get("homeassistant.helpers.aiohttp_client")
    if aio_client is None:
        aio_client = types.ModuleType("homeassistant.helpers.aiohttp_client")
        sys.modules["homeassistant.helpers.aiohttp_client"] = aio_client
    aio_client.async_get_clientsession = lambda hass: getattr(hass, "_http_session", None)
    ha_helpers.aiohttp_client = aio_client

    # homeassistant.helpers.config_entry_oauth2_flow
    oauth_flow = sys.modules.get("homeassistant.helpers.config_entry_oauth2_flow")
    if oauth_flow is None:
        oauth_flow = types.ModuleType("homeassistant.helpers.config_entry_oauth2_flow")
        sys.modules["homeassistant.helpers.config_entry_oauth2_flow"] = oauth_flow
    if not hasattr(oauth_flow, "LocalOAuth2ImplementationWithPkce"):
        class LocalOAuth2ImplementationWithPkce:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

        oauth_flow.LocalOAuth2ImplementationWithPkce = LocalOAuth2ImplementationWithPkce
    if not hasattr(oauth_flow, "OAuth2TokenRequestError"):
        class OAuth2TokenRequestError(Exception):
            pass

        oauth_flow.OAuth2TokenRequestError = OAuth2TokenRequestError
    if not hasattr(oauth_flow, "OAuth2TokenRequestReauthError"):
        class OAuth2TokenRequestReauthError(oauth_flow.OAuth2TokenRequestError):
            pass

        oauth_flow.OAuth2TokenRequestReauthError = OAuth2TokenRequestReauthError

    # Always provide a controllable OAuth2Session and async_get_config_entry_implementation
    class StubOAuth2Session:
        def __init__(self, hass: Any, config_entry: Any, implementation: Any) -> None:
            self.hass = hass
            self.config_entry = config_entry
            self.implementation = implementation
            self.token = dict(config_entry.data.get("token") or {})

        async def async_ensure_token_valid(self) -> None:
            hook = getattr(self.hass, "_oauth_refresh_hook", None)
            if hook is not None:
                res = hook(self)
                if asyncio.iscoroutine(res):
                    await res

    async def _async_get_impl(hass: Any, entry: Any) -> Any:
        return object()

    oauth_flow.OAuth2Session = StubOAuth2Session
    oauth_flow.async_register_implementation = lambda *args, **kwargs: None
    oauth_flow.async_get_config_entry_implementation = _async_get_impl
    if not hasattr(oauth_flow, "AbstractOAuth2FlowHandler"):
        class AbstractOAuth2FlowHandler:
            hass: Any = None
            source: str = "user"
            _reauth_entry: Any = None

            def __init_subclass__(cls, domain: str | None = None, **kwargs: Any) -> None:
                super().__init_subclass__(**kwargs)

            async def async_step_user(self, user_input: dict[str, Any] | None = None) -> dict[str, Any]:
                return {"type": "external", "step_id": "auth"}

            def _get_reauth_entry(self) -> Any:
                return self._reauth_entry

            def async_show_form(
                self,
                *,
                step_id: str,
                data_schema: Any = None,
                errors: dict[str, str] | None = None,
                description_placeholders: dict[str, str] | None = None,
            ) -> dict[str, Any]:
                return {
                    "type": "form",
                    "step_id": step_id,
                    "data_schema": data_schema,
                    "errors": errors or {},
                    "description_placeholders": description_placeholders,
                }

            def async_create_entry(
                self,
                *,
                title: str,
                data: dict[str, Any],
            ) -> dict[str, Any]:
                return {"type": "create_entry", "title": title, "data": data}

            def async_update_reload_and_abort(
                self,
                entry: Any,
                *,
                data: dict[str, Any],
            ) -> dict[str, Any]:
                return {
                    "type": "abort",
                    "reason": "reauth_successful",
                    "entry": entry,
                    "data": data,
                }

        oauth_flow.AbstractOAuth2FlowHandler = AbstractOAuth2FlowHandler
    ha_helpers.config_entry_oauth2_flow = oauth_flow

    # homeassistant.helpers.selector
    if "homeassistant.helpers.selector" not in sys.modules:
        from enum import StrEnum

        sel_mod = types.ModuleType("homeassistant.helpers.selector")

        class SelectSelectorMode(StrEnum):
            LIST = "list"
            DROPDOWN = "dropdown"

        def SelectOptionDict(*, value: str, label: str) -> dict[str, str]:
            return {"value": value, "label": label}

        @dataclass
        class SelectSelectorConfig:
            options: list[Any]
            multiple: bool = False
            mode: SelectSelectorMode = SelectSelectorMode.DROPDOWN

        class SelectSelector:
            def __init__(self, config: SelectSelectorConfig) -> None:
                self.config = config

        sel_mod.SelectSelectorMode = SelectSelectorMode
        sel_mod.SelectOptionDict = SelectOptionDict
        sel_mod.SelectSelectorConfig = SelectSelectorConfig
        sel_mod.SelectSelector = SelectSelector
        sys.modules["homeassistant.helpers.selector"] = sel_mod
        ha_helpers.selector = sel_mod


_install_stubs()

import aiohttp  # noqa: E402
from homeassistant.config_entries import SOURCE_REAUTH  # noqa: E402
from homeassistant.helpers import (  # noqa: E402
    area_registry as ar,
    config_entry_oauth2_flow,
    floor_registry as fr,
)

from custom_components.ai_appliances import room_links  # noqa: E402
from custom_components.ai_appliances.config_flow import (  # noqa: E402
    AiAppliancesConfigFlow,
    AiAppliancesOptionsFlow,
)
from custom_components.ai_appliances.const import (  # noqa: E402
    API_BASE_URL,
    CONF_BACKEND_URL,
    CONF_CREATE_FROM_AREAS,
    DEFAULT_BACKEND_URL,
    UNLINKED_AREA_VALUE,
)


@dataclass
class FakeConfigEntry:
    entry_id: str = "entry-1"
    data: dict[str, Any] = field(default_factory=dict)
    options: dict[str, Any] = field(default_factory=dict)


class FakeHttpResponse:
    def __init__(self, status: int, payload: Any = None) -> None:
        self.status = status
        self._payload = payload

    async def __aenter__(self) -> FakeHttpResponse:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    async def json(self, content_type: Any = None) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeHttpSession:
    def __init__(self, responses: list[Any] | None = None) -> None:
        self.responses = list(responses or [])
        self.requests: list[dict[str, Any]] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        json: Any = None,
        headers: dict[str, str] | None = None,
    ) -> FakeHttpResponse:
        self.requests.append(
            {
                "method": method,
                "url": url,
                "json": json,
                "headers": dict(headers or {}),
            }
        )
        if not self.responses:
            raise AssertionError(f"Unexpected HTTP call: {method} {url}")
        nxt = self.responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


class FakeHass:
    def __init__(
        self,
        *,
        areas: list[ar.AreaEntry] | None = None,
        floors: list[fr.FloorEntry] | None = None,
        http_session: FakeHttpSession | None = None,
        language: str = "en",
        oauth_refresh_hook: Any = None,
    ) -> None:
        self.data: dict[str, Any] = {}
        self.config = types.SimpleNamespace(language=language)
        self._areas = ar.AreaRegistry(areas)
        self._floors = fr.FloorRegistry(floors)
        self._http_session = http_session or FakeHttpSession()
        self._oauth_refresh_hook = oauth_refresh_hook


def _schema_fields(schema: Any) -> dict[str, tuple[Any, Any]]:
    """Return {field_name: (marker, selector)} for inspecting vol.Schema in tests."""
    out: dict[str, tuple[Any, Any]] = {}
    for marker, validator in schema.schema.items():
        out[str(marker.schema)] = (marker, validator)
    return out


def _sample_areas_and_floors() -> tuple[list[ar.AreaEntry], list[fr.FloorEntry]]:
    floors = [
        fr.FloorEntry(floor_id="floor_1", name="Первый этаж", level=1, aliases={"1 этаж"}),
        fr.FloorEntry(floor_id="floor_2", name="Второй этаж", level=2, aliases=set()),
    ]
    areas = [
        ar.AreaEntry(id="kitchen", name="Кухня", aliases={"Kitchen"}, floor_id="floor_1"),
        ar.AreaEntry(id="bedroom_2", name="Спальня", aliases=set(), floor_id="floor_2"),
        ar.AreaEntry(id="balcony", name="Балкон", aliases=set(), floor_id="floor_1"),
    ]
    return areas, floors


def _sample_oauth_data(token: str = "aat_fresh_token") -> dict[str, Any]:
    return {
        "auth_implementation": "ai_appliances",
        "token": {
            "access_token": token,
            "refresh_token": "aar_refresh",
            "expires_in": 3600,
            "token_type": "Bearer",
        },
    }


def _make_config_flow(hass: FakeHass, *, source: str = "user", reauth_entry: Any = None) -> AiAppliancesConfigFlow:
    flow = AiAppliancesConfigFlow()
    flow.hass = hass
    flow.source = source
    flow._reauth_entry = reauth_entry
    return flow


def _make_options_flow(hass: FakeHass, entry: FakeConfigEntry) -> AiAppliancesOptionsFlow:
    flow = AiAppliancesOptionsFlow()
    flow.hass = hass
    flow.config_entry = entry
    return flow


class TestConfigFlowRoomLinks(unittest.IsolatedAsyncioTestCase):
    async def test_zero_ha_areas_skips_wizard_and_creates_entry(self) -> None:
        session = FakeHttpSession()
        hass = FakeHass(areas=[], floors=[], http_session=session)
        flow = _make_config_flow(hass)
        oauth_data = _sample_oauth_data()

        res = await flow.async_oauth_create_entry(oauth_data)

        self.assertEqual(res["type"], "create_entry")
        self.assertEqual(res["title"], "AI Appliances")
        self.assertEqual(res["data"], oauth_data)
        self.assertEqual(session.requests, [])

    async def test_config_flow_prefills_suggestions_and_saves_links_and_created_rooms(self) -> None:
        areas, floors = _sample_areas_and_floors()
        suggest_resp = {
            "homeName": "Квартира",
            "rooms": [
                {
                    "id": 101,
                    "name": "Кухня",
                    "type": "kitchen",
                    "floorId": 10,
                    "floorName": "Первый этаж",
                    "floorLevel": 1,
                    "linkedAreaId": None,
                    "suggestedAreaId": "kitchen",
                },
                {
                    "id": 102,
                    "name": "Кабинет",
                    "type": "office",
                    "floorId": None,
                    "floorName": None,
                    "floorLevel": None,
                    "linkedAreaId": None,
                    "suggestedAreaId": None,
                },
            ],
            "unmatchedAreas": [
                {"areaId": "bedroom_2", "name": "Спальня", "inferredType": "bedroom", "floorId": "floor_2"},
                {"areaId": "balcony", "name": "Балкон", "inferredType": "balcony", "floorId": "floor_1"},
            ],
        }
        session = FakeHttpSession(
            [
                FakeHttpResponse(200, suggest_resp),
                FakeHttpResponse(200, {"links": [{"roomId": 101, "haAreaId": "kitchen"}], "createdRooms": []}),
            ]
        )
        hass = FakeHass(areas=areas, floors=floors, http_session=session, language="ru")
        flow = _make_config_flow(hass)
        oauth_data = _sample_oauth_data("aat_tok_1")

        step = await flow.async_oauth_create_entry(oauth_data)

        self.assertEqual(step["type"], "form")
        self.assertEqual(step["step_id"], "room_links")
        self.assertEqual(step["description_placeholders"], {"home_name": "Квартира"})

        # Verify POST /api/hub/room-links/suggest request contract (§4.1)
        self.assertEqual(len(session.requests), 1)
        req0 = session.requests[0]
        self.assertEqual(req0["method"], "POST")
        self.assertEqual(req0["url"], f"{API_BASE_URL}/hub/room-links/suggest")
        self.assertEqual(req0["headers"]["Authorization"], "Bearer aat_tok_1")
        self.assertEqual(
            req0["json"],
            {
                "areas": [
                    {"areaId": "kitchen", "name": "Кухня", "aliases": ["Kitchen"], "floorId": "floor_1"},
                    {"areaId": "bedroom_2", "name": "Спальня", "aliases": [], "floorId": "floor_2"},
                    {"areaId": "balcony", "name": "Балкон", "aliases": [], "floorId": "floor_1"},
                ],
                "floors": [
                    {"floorId": "floor_1", "name": "Первый этаж", "level": 1, "aliases": ["1 этаж"]},
                    {"floorId": "floor_2", "name": "Второй этаж", "level": 2, "aliases": []},
                ],
            },
        )

        # Verify form fields, prefills, localized unlinked option, and create_from_areas default
        fields = _schema_fields(step["data_schema"])
        self.assertIn("Кухня (Первый этаж)", fields)
        self.assertIn("Кабинет", fields)
        self.assertIn(CONF_CREATE_FROM_AREAS, fields)

        kitchen_marker, kitchen_sel = fields["Кухня (Первый этаж)"]
        self.assertEqual(kitchen_marker.default, "kitchen")
        self.assertEqual(kitchen_sel.config.options[0], {"value": UNLINKED_AREA_VALUE, "label": "Не связывать"})

        office_marker, _ = fields["Кабинет"]
        self.assertEqual(office_marker.default, UNLINKED_AREA_VALUE)

        create_marker, create_sel = fields[CONF_CREATE_FROM_AREAS]
        self.assertEqual(create_marker.default, [])
        self.assertTrue(create_sel.config.multiple)

        # Submit form: keep Кухня -> kitchen, leave Кабинет unlinked, create room from balcony
        done = await flow.async_step_room_links(
            {
                "Кухня (Первый этаж)": "kitchen",
                "Кабинет": UNLINKED_AREA_VALUE,
                CONF_CREATE_FROM_AREAS: ["balcony"],
            }
        )
        self.assertEqual(done["type"], "create_entry")
        self.assertEqual(done["data"], oauth_data)

        # Verify PUT /api/hub/room-links payload (§4.2)
        self.assertEqual(len(session.requests), 2)
        req1 = session.requests[1]
        self.assertEqual(req1["method"], "PUT")
        self.assertEqual(req1["url"], f"{API_BASE_URL}/hub/room-links")
        self.assertEqual(req1["headers"]["Authorization"], "Bearer aat_tok_1")
        self.assertEqual(
            req1["json"],
            {
                "links": [{"roomId": 101, "haAreaId": "kitchen"}],
                "createFromAreas": [
                    {
                        "haAreaId": "balcony",
                        "name": "Балкон",
                        "floorLevel": 1,
                        "floorName": "Первый этаж",
                    }
                ],
            },
        )

    async def test_zero_home_rooms_preselects_create_from_areas(self) -> None:
        areas, floors = _sample_areas_and_floors()
        suggest_resp = {
            "homeName": "Новый дом",
            "rooms": [],
            "unmatchedAreas": [
                {"areaId": "kitchen", "name": "Кухня", "inferredType": "kitchen", "floorId": "floor_1"},
                {"areaId": "bedroom_2", "name": "Спальня", "inferredType": "bedroom", "floorId": "floor_2"},
                {"areaId": "balcony", "name": "Балкон", "inferredType": "balcony", "floorId": "floor_1"},
            ],
        }
        session = FakeHttpSession(
            [
                FakeHttpResponse(200, suggest_resp),
                FakeHttpResponse(200, {"links": [], "createdRooms": []}),
            ]
        )
        hass = FakeHass(areas=areas, floors=floors, http_session=session)
        flow = _make_config_flow(hass)

        step = await flow.async_oauth_create_entry(_sample_oauth_data())
        self.assertEqual(step["type"], "form")
        self.assertEqual(step["step_id"], "room_links")

        fields = _schema_fields(step["data_schema"])
        self.assertEqual(list(fields.keys()), [CONF_CREATE_FROM_AREAS])
        create_marker, _ = fields[CONF_CREATE_FROM_AREAS]
        self.assertEqual(create_marker.default, ["kitchen", "bedroom_2", "balcony"])

        done = await flow.async_step_room_links({CONF_CREATE_FROM_AREAS: ["kitchen", "bedroom_2"]})
        self.assertEqual(done["type"], "create_entry")
        self.assertEqual(
            session.requests[1]["json"],
            {
                "links": [],
                "createFromAreas": [
                    {"haAreaId": "kitchen", "name": "Кухня", "floorLevel": 1, "floorName": "Первый этаж"},
                    {"haAreaId": "bedroom_2", "name": "Спальня", "floorLevel": 2, "floorName": "Второй этаж"},
                ],
            },
        )

    async def test_duplicate_area_between_rooms_or_create_from_areas_shows_form_error(self) -> None:
        areas, floors = _sample_areas_and_floors()
        suggest_resp = {
            "homeName": "Дом",
            "rooms": [
                {"id": 1, "name": "Комната 1", "type": "other", "floorId": None, "floorName": None, "floorLevel": None, "linkedAreaId": None, "suggestedAreaId": None},
                {"id": 2, "name": "Комната 2", "type": "other", "floorId": None, "floorName": None, "floorLevel": None, "linkedAreaId": None, "suggestedAreaId": None},
            ],
            "unmatchedAreas": [],
        }
        session = FakeHttpSession(
            [
                FakeHttpResponse(200, suggest_resp),
                FakeHttpResponse(200, {"links": [], "createdRooms": []}),
            ]
        )
        hass = FakeHass(areas=areas, floors=floors, http_session=session)
        flow = _make_config_flow(hass)
        await flow.async_oauth_create_entry(_sample_oauth_data())

        # Case 1: two rooms pick the same area
        err1 = await flow.async_step_room_links(
            {"Комната 1": "kitchen", "Комната 2": "kitchen", CONF_CREATE_FROM_AREAS: []}
        )
        self.assertEqual(err1["type"], "form")
        self.assertEqual(err1["errors"]["base"], "duplicate_area")
        self.assertEqual(err1["errors"]["Комната 1"], "duplicate_area")
        self.assertEqual(err1["errors"]["Комната 2"], "duplicate_area")
        self.assertEqual(len(session.requests), 1)  # PUT must NOT be called

        # User choices preserved on re-render
        f1 = _schema_fields(err1["data_schema"])
        self.assertEqual(f1["Комната 1"][0].default, "kitchen")
        self.assertEqual(f1["Комната 2"][0].default, "kitchen")

        # Case 2: room + create_from_areas overlap on the same area
        err2 = await flow.async_step_room_links(
            {"Комната 1": "kitchen", "Комната 2": UNLINKED_AREA_VALUE, CONF_CREATE_FROM_AREAS: ["kitchen"]}
        )
        self.assertEqual(err2["type"], "form")
        self.assertEqual(err2["errors"]["base"], "duplicate_area")
        self.assertEqual(err2["errors"]["Комната 1"], "duplicate_area")
        self.assertEqual(err2["errors"][CONF_CREATE_FROM_AREAS], "duplicate_area")
        self.assertEqual(len(session.requests), 1)

        # Case 3: fix overlap -> succeeds
        done = await flow.async_step_room_links(
            {"Комната 1": "kitchen", "Комната 2": "bedroom_2", CONF_CREATE_FROM_AREAS: ["balcony"]}
        )
        self.assertEqual(done["type"], "create_entry")
        self.assertEqual(len(session.requests), 2)

    async def test_backend_422_resurfaces_form_error_and_allows_retry(self) -> None:
        areas, floors = _sample_areas_and_floors()
        suggest_resp = {
            "homeName": "Дом",
            "rooms": [
                {"id": 1, "name": "Кухня", "type": "kitchen", "floorId": None, "floorName": None, "floorLevel": None, "linkedAreaId": None, "suggestedAreaId": "kitchen"},
            ],
            "unmatchedAreas": [],
        }
        session = FakeHttpSession(
            [
                FakeHttpResponse(200, suggest_resp),
                FakeHttpResponse(
                    422,
                    {"errors": [{"message": "Each Home Assistant area can only be linked once.", "field": "links", "rule": "unique"}]},
                ),
                FakeHttpResponse(
                    422,
                    {"errors": [{"message": "Room not found in this home.", "field": "links", "rule": "exists"}]},
                ),
                FakeHttpResponse(200, {"links": [], "createdRooms": []}),
            ]
        )
        hass = FakeHass(areas=areas, floors=floors, http_session=session)
        flow = _make_config_flow(hass)
        await flow.async_oauth_create_entry(_sample_oauth_data())

        res_dup = await flow.async_step_room_links({"Кухня": "kitchen", CONF_CREATE_FROM_AREAS: []})
        self.assertEqual(res_dup["type"], "form")
        self.assertEqual(res_dup["errors"]["base"], "duplicate_area")

        res_val = await flow.async_step_room_links({"Кухня": "kitchen", CONF_CREATE_FROM_AREAS: []})
        self.assertEqual(res_val["type"], "form")
        self.assertEqual(res_val["errors"]["base"], "validation_failed")

        done = await flow.async_step_room_links({"Кухня": UNLINKED_AREA_VALUE, CONF_CREATE_FROM_AREAS: []})
        self.assertEqual(done["type"], "create_entry")

    async def test_backend_network_or_5xx_error_gracefully_skips_step(self) -> None:
        areas, floors = _sample_areas_and_floors()
        oauth_data = _sample_oauth_data()

        # Network error on POST /suggest
        hass1 = FakeHass(
            areas=areas,
            floors=floors,
            http_session=FakeHttpSession([aiohttp.ClientError("connection refused")]),
        )
        flow1 = _make_config_flow(hass1)
        with self.assertLogs("custom_components.ai_appliances.config_flow", level="WARNING"):
            res1 = await flow1.async_oauth_create_entry(oauth_data)
        self.assertEqual(res1["type"], "create_entry")
        self.assertEqual(res1["data"], oauth_data)

        # HTTP 500 on POST /suggest
        hass2 = FakeHass(
            areas=areas,
            floors=floors,
            http_session=FakeHttpSession([FakeHttpResponse(500, {"error": "boom"})]),
        )
        flow2 = _make_config_flow(hass2)
        with self.assertLogs("custom_components.ai_appliances.config_flow", level="WARNING"):
            res2 = await flow2.async_oauth_create_entry(oauth_data)
        self.assertEqual(res2["type"], "create_entry")

        # Network error on PUT /room-links
        hass3 = FakeHass(
            areas=areas,
            floors=floors,
            http_session=FakeHttpSession(
                [
                    FakeHttpResponse(200, {"homeName": "Дом", "rooms": [], "unmatchedAreas": []}),
                    aiohttp.ClientError("timeout"),
                ]
            ),
        )
        flow3 = _make_config_flow(hass3)
        step3 = await flow3.async_oauth_create_entry(oauth_data)
        self.assertEqual(step3["type"], "form")
        with self.assertLogs("custom_components.ai_appliances.config_flow", level="WARNING"):
            res3 = await flow3.async_step_room_links({CONF_CREATE_FROM_AREAS: ["kitchen"]})
        self.assertEqual(res3["type"], "create_entry")
        self.assertEqual(res3["data"], oauth_data)

    async def test_reauth_runs_wizard_and_updates_existing_entry(self) -> None:
        areas, floors = _sample_areas_and_floors()
        reauth_entry = FakeConfigEntry(entry_id="old-entry", data={"dev_token": "old"})
        new_oauth = _sample_oauth_data("aat_reauth")
        session = FakeHttpSession(
            [
                FakeHttpResponse(
                    200,
                    {
                        "homeName": "Дача",
                        "rooms": [
                            {"id": 5, "name": "Кухня", "type": "kitchen", "floorId": None, "floorName": None, "floorLevel": None, "linkedAreaId": None, "suggestedAreaId": "kitchen"}
                        ],
                        "unmatchedAreas": [],
                    },
                ),
                FakeHttpResponse(200, {"links": [{"roomId": 5, "haAreaId": "kitchen"}], "createdRooms": []}),
            ]
        )
        hass = FakeHass(areas=areas, floors=floors, http_session=session)
        flow = _make_config_flow(hass, source=SOURCE_REAUTH, reauth_entry=reauth_entry)

        step = await flow.async_oauth_create_entry(new_oauth)
        self.assertEqual(step["type"], "form")
        self.assertEqual(step["step_id"], "room_links")
        self.assertEqual(_schema_fields(step["data_schema"])["Кухня"][0].default, "kitchen")

        done = await flow.async_step_room_links({"Кухня": "kitchen", CONF_CREATE_FROM_AREAS: []})
        self.assertEqual(done["type"], "abort")
        self.assertEqual(done["reason"], "reauth_successful")
        self.assertIs(done["entry"], reauth_entry)
        self.assertEqual(done["data"], new_oauth)

    async def test_reauth_soft_skips_on_backend_error(self) -> None:
        areas, floors = _sample_areas_and_floors()
        reauth_entry = FakeConfigEntry(entry_id="old-entry")
        new_oauth = _sample_oauth_data("aat_reauth_err")
        hass = FakeHass(
            areas=areas,
            floors=floors,
            http_session=FakeHttpSession([FakeHttpResponse(503, None)]),
        )
        flow = _make_config_flow(hass, source=SOURCE_REAUTH, reauth_entry=reauth_entry)

        with self.assertLogs("custom_components.ai_appliances.config_flow", level="WARNING"):
            done = await flow.async_oauth_create_entry(new_oauth)
        self.assertEqual(done["type"], "abort")
        self.assertEqual(done["reason"], "reauth_successful")
        self.assertIs(done["entry"], reauth_entry)
        self.assertEqual(done["data"], new_oauth)


class TestOptionsFlow(unittest.IsolatedAsyncioTestCase):
    async def test_init_shows_native_menu_and_backend_url_step_preserves_options(self) -> None:
        entry = FakeConfigEntry(
            data=_sample_oauth_data(),
            options={CONF_BACKEND_URL: "wss://custom.example/ha-channel"},
        )
        hass = FakeHass()
        flow = _make_options_flow(hass, entry)

        menu = await flow.async_step_init()
        self.assertEqual(menu["type"], "menu")
        self.assertEqual(menu["step_id"], "init")
        self.assertEqual(menu["menu_options"], ["room_links", "backend_url"])

        url_form = await flow.async_step_backend_url()
        self.assertEqual(url_form["type"], "form")
        self.assertEqual(url_form["step_id"], "backend_url")
        self.assertEqual(_schema_fields(url_form["data_schema"])[CONF_BACKEND_URL][0].default, "wss://custom.example/ha-channel")

        saved = await flow.async_step_backend_url({CONF_BACKEND_URL: DEFAULT_BACKEND_URL})
        self.assertEqual(saved["type"], "create_entry")
        self.assertEqual(saved["data"][CONF_BACKEND_URL], DEFAULT_BACKEND_URL)

    async def test_options_room_links_prefills_only_linked_area_id_not_suggested(self) -> None:
        areas, floors = _sample_areas_and_floors()
        entry = FakeConfigEntry(
            data=_sample_oauth_data("aat_opt"),
            options={CONF_BACKEND_URL: "wss://custom.example/ha-channel"},
        )
        suggest_resp = {
            "homeName": "Квартира",
            "rooms": [
                {
                    "id": 101,
                    "name": "Кухня",
                    "type": "kitchen",
                    "floorId": None,
                    "floorName": None,
                    "floorLevel": None,
                    "linkedAreaId": "kitchen",
                    "suggestedAreaId": None,
                },
                {
                    "id": 102,
                    "name": "Спальня",
                    "type": "bedroom",
                    "floorId": None,
                    "floorName": None,
                    "floorLevel": None,
                    "linkedAreaId": None,
                    "suggestedAreaId": "bedroom_2",  # MUST NOT be prefilled in options_flow!
                },
                {
                    "id": 103,
                    "name": "Старая кладовка",
                    "type": "storage",
                    "floorId": None,
                    "floorName": None,
                    "floorLevel": None,
                    "linkedAreaId": "deleted_area_99",  # Missing in live HA -> kept selectable
                    "suggestedAreaId": None,
                },
            ],
            "unmatchedAreas": [],
        }
        session = FakeHttpSession(
            [
                FakeHttpResponse(200, suggest_resp),
                FakeHttpResponse(200, {"links": [], "createdRooms": []}),
            ]
        )
        hass = FakeHass(areas=areas, floors=floors, http_session=session, language="ro")
        flow = _make_options_flow(hass, entry)

        form = await flow.async_step_room_links()
        self.assertEqual(form["type"], "form")
        self.assertEqual(form["step_id"], "room_links")

        fields = _schema_fields(form["data_schema"])
        self.assertEqual(fields["Кухня"][0].default, "kitchen")
        self.assertEqual(fields["Спальня"][0].default, UNLINKED_AREA_VALUE)
        self.assertEqual(fields["Старая кладовка"][0].default, "deleted_area_99")
        self.assertEqual(fields[CONF_CREATE_FROM_AREAS][0].default, [])

        # Verify Romanian labels for unlinked sentinel & missing linked area
        self.assertEqual(fields["Кухня"][1].config.options[0], {"value": UNLINKED_AREA_VALUE, "label": "Nu lega"})
        missing_opts = [o for o in fields["Старая кладовка"][1].config.options if o["value"] == "deleted_area_99"]
        self.assertEqual(len(missing_opts), 1)
        self.assertIn("negăsită în Home Assistant", missing_opts[0]["label"])

        # Submit: keep Кухня, link Спальня -> bedroom_2, unlink Старая кладовка
        done = await flow.async_step_room_links(
            {
                "Кухня": "kitchen",
                "Спальня": "bedroom_2",
                "Старая кладовка": UNLINKED_AREA_VALUE,
                CONF_CREATE_FROM_AREAS: [],
            }
        )
        self.assertEqual(done["type"], "create_entry")
        # Existing options (custom backend_url) must be preserved!
        self.assertEqual(done["data"], {CONF_BACKEND_URL: "wss://custom.example/ha-channel"})
        self.assertEqual(
            session.requests[1]["json"],
            {
                "links": [
                    {"roomId": 101, "haAreaId": "kitchen"},
                    {"roomId": 102, "haAreaId": "bedroom_2"},
                ],
                "createFromAreas": [],
            },
        )

    async def test_options_zero_home_rooms_does_not_auto_preselect_create_from_areas(self) -> None:
        areas, floors = _sample_areas_and_floors()
        entry = FakeConfigEntry(data=_sample_oauth_data("aat_opt"))
        session = FakeHttpSession([FakeHttpResponse(200, {"homeName": "Дом", "rooms": [], "unmatchedAreas": []})])
        hass = FakeHass(areas=areas, floors=floors, http_session=session)
        flow = _make_options_flow(hass, entry)

        form = await flow.async_step_room_links()
        self.assertEqual(form["type"], "form")
        self.assertEqual(_schema_fields(form["data_schema"])[CONF_CREATE_FROM_AREAS][0].default, [])

    async def test_options_room_links_error_and_abort_paths(self) -> None:
        areas, floors = _sample_areas_and_floors()

        # 1. Phase 1 dev_token entry (no OAuth token) -> reauth_required
        p1_flow = _make_options_flow(FakeHass(areas=areas, floors=floors), FakeConfigEntry(data={"dev_token": "x"}))
        res_p1 = await p1_flow.async_step_room_links()
        self.assertEqual(res_p1, {"type": "abort", "reason": "reauth_required"})

        # 2. Zero HA areas -> no_areas
        no_areas_flow = _make_options_flow(FakeHass(areas=[], floors=[]), FakeConfigEntry(data=_sample_oauth_data()))
        res_no_areas = await no_areas_flow.async_step_room_links()
        self.assertEqual(res_no_areas, {"type": "abort", "reason": "no_areas"})

        # 3. OAuth refresh fails with reauth -> reauth_required
        def _raise_reauth(_session: Any) -> None:
            raise config_entry_oauth2_flow.OAuth2TokenRequestReauthError("revoked")

        reauth_hass = FakeHass(areas=areas, floors=floors, oauth_refresh_hook=_raise_reauth)
        res_reauth = await _make_options_flow(reauth_hass, FakeConfigEntry(data=_sample_oauth_data())).async_step_room_links()
        self.assertEqual(res_reauth, {"type": "abort", "reason": "reauth_required"})

        # 4. POST /suggest HTTP 401 -> reauth_required
        unauth_hass = FakeHass(areas=areas, floors=floors, http_session=FakeHttpSession([FakeHttpResponse(401, None)]))
        res_401 = await _make_options_flow(unauth_hass, FakeConfigEntry(data=_sample_oauth_data())).async_step_room_links()
        self.assertEqual(res_401, {"type": "abort", "reason": "reauth_required"})

        # 5. POST /suggest network error -> cannot_connect
        net_hass = FakeHass(
            areas=areas,
            floors=floors,
            http_session=FakeHttpSession([aiohttp.ClientError("offline")]),
        )
        with self.assertLogs("custom_components.ai_appliances.config_flow", level="WARNING"):
            res_net = await _make_options_flow(net_hass, FakeConfigEntry(data=_sample_oauth_data())).async_step_room_links()
        self.assertEqual(res_net, {"type": "abort", "reason": "cannot_connect"})

        # 6. PUT /room-links network error -> re-shows form with cannot_connect (allows retry)
        retry_session = FakeHttpSession(
            [
                FakeHttpResponse(200, {"homeName": "Дом", "rooms": [{"id": 1, "name": "Кухня", "type": "kitchen", "floorId": None, "floorName": None, "floorLevel": None, "linkedAreaId": None, "suggestedAreaId": None}], "unmatchedAreas": []}),
                aiohttp.ClientError("temporary"),
                FakeHttpResponse(200, {"links": [{"roomId": 1, "haAreaId": "kitchen"}], "createdRooms": []}),
            ]
        )
        retry_hass = FakeHass(areas=areas, floors=floors, http_session=retry_session)
        retry_flow = _make_options_flow(retry_hass, FakeConfigEntry(data=_sample_oauth_data()))
        await retry_flow.async_step_room_links()

        with self.assertLogs("custom_components.ai_appliances.config_flow", level="WARNING"):
            err_form = await retry_flow.async_step_room_links({"Кухня": "kitchen", CONF_CREATE_FROM_AREAS: []})
        self.assertEqual(err_form["type"], "form")
        self.assertEqual(err_form["errors"], {"base": "cannot_connect"})
        self.assertEqual(_schema_fields(err_form["data_schema"])["Кухня"][0].default, "kitchen")

        # Retry succeeds
        done = await retry_flow.async_step_room_links({"Кухня": "kitchen", CONF_CREATE_FROM_AREAS: []})
        self.assertEqual(done["type"], "create_entry")

    async def test_options_room_links_duplicate_and_422_handling(self) -> None:
        areas, floors = _sample_areas_and_floors()
        suggest_resp = {
            "homeName": "Дом",
            "rooms": [
                {"id": 1, "name": "Кухня", "type": "kitchen", "floorId": None, "floorName": None, "floorLevel": None, "linkedAreaId": "kitchen", "suggestedAreaId": None},
                {"id": 2, "name": "Спальня", "type": "bedroom", "floorId": None, "floorName": None, "floorLevel": None, "linkedAreaId": None, "suggestedAreaId": None},
            ],
            "unmatchedAreas": [],
        }
        session = FakeHttpSession(
            [
                FakeHttpResponse(200, suggest_resp),
                FakeHttpResponse(
                    422,
                    {"errors": [{"message": "duplicate", "field": "createFromAreas", "rule": "unique"}]},
                ),
                FakeHttpResponse(200, {"links": [{"roomId": 1, "haAreaId": "kitchen"}], "createdRooms": []}),
            ]
        )
        hass = FakeHass(areas=areas, floors=floors, http_session=session)
        flow = _make_options_flow(hass, FakeConfigEntry(data=_sample_oauth_data()))
        await flow.async_step_room_links()

        # Client-side duplicate check blocks PUT
        dup = await flow.async_step_room_links({"Кухня": "kitchen", "Спальня": "kitchen", CONF_CREATE_FROM_AREAS: []})
        self.assertEqual(dup["type"], "form")
        self.assertEqual(dup["errors"]["base"], "duplicate_area")
        self.assertEqual(dup["errors"]["Кухня"], "duplicate_area")
        self.assertEqual(dup["errors"]["Спальня"], "duplicate_area")
        self.assertEqual(len(session.requests), 1)

        # Server-side 422 maps to form errors and allows retry
        err422 = await flow.async_step_room_links(
            {"Кухня": "kitchen", "Спальня": UNLINKED_AREA_VALUE, CONF_CREATE_FROM_AREAS: ["balcony"]}
        )
        self.assertEqual(err422["type"], "form")
        self.assertEqual(err422["errors"]["base"], "duplicate_area")
        self.assertEqual(err422["errors"][CONF_CREATE_FROM_AREAS], "duplicate_area")

        done = await flow.async_step_room_links(
            {"Кухня": "kitchen", "Спальня": UNLINKED_AREA_VALUE, CONF_CREATE_FROM_AREAS: []}
        )
        self.assertEqual(done["type"], "create_entry")


class TestFieldKeyCollisionsAndTranslations(unittest.TestCase):
    def test_duplicate_room_names_and_reserved_key_collision_are_disambiguated(self) -> None:
        areas, floors = _sample_areas_and_floors()
        suggest = {
            "homeName": "Дом",
            "rooms": [
                {"id": 1, "name": "Спальня", "type": "bedroom", "floorId": None, "floorName": None, "floorLevel": None, "linkedAreaId": None, "suggestedAreaId": "kitchen"},
                {"id": 2, "name": "Спальня", "type": "bedroom", "floorId": None, "floorName": None, "floorLevel": None, "linkedAreaId": None, "suggestedAreaId": "bedroom_2"},
                {"id": 3, "name": CONF_CREATE_FROM_AREAS, "type": "other", "floorId": None, "floorName": None, "floorLevel": None, "linkedAreaId": None, "suggestedAreaId": None},
            ],
            "unmatchedAreas": [],
        }
        live_areas, live_floors = room_links.collect_ha_areas_and_floors(FakeHass(areas=areas, floors=floors))
        state = room_links.RoomLinksFormState.from_suggest_response(
            suggest, live_areas, live_floors, prefill_suggestions=True
        )
        keys = [k for k, _ in state.room_fields]
        self.assertEqual(keys, ["Спальня", "Спальня #2", f"{CONF_CREATE_FROM_AREAS} #3"])

    def test_translation_files_have_identical_keys_and_placeholders(self) -> None:
        base = Path(__file__).resolve().parents[1] / "custom_components" / "ai_appliances"
        strings = json.loads((base / "strings.json").read_text(encoding="utf-8"))
        en = json.loads((base / "translations" / "en.json").read_text(encoding="utf-8"))
        ru = json.loads((base / "translations" / "ru.json").read_text(encoding="utf-8"))
        ro = json.loads((base / "translations" / "ro.json").read_text(encoding="utf-8"))

        self.assertEqual(strings, en)

        def _collect_key_paths(obj: Mapping[str, Any], prefix: str = "") -> set[str]:
            paths: set[str] = set()
            for k, v in obj.items():
                path = f"{prefix}.{k}" if prefix else k
                if isinstance(v, Mapping):
                    paths |= _collect_key_paths(v, path)
                else:
                    paths.add(path)
            return paths

        expected_keys = _collect_key_paths(strings)
        self.assertEqual(_collect_key_paths(ru), expected_keys)
        self.assertEqual(_collect_key_paths(ro), expected_keys)

        # Ensure {home_name} placeholder exists in all languages for both steps
        for lang_name, doc in (("en", en), ("ru", ru), ("ro", ro)):
            self.assertIn("{home_name}", doc["config"]["step"]["room_links"]["description"], lang_name)
            self.assertIn("{home_name}", doc["options"]["step"]["room_links"]["description"], lang_name)
            self.assertEqual(
                set(doc["options"]["step"]["init"]["menu_options"].keys()),
                {"room_links", "backend_url"},
                lang_name,
            )


if __name__ == "__main__":
    unittest.main()
