"""Outbound channel to the AI Appliances voice backend (ADR-0007).

One WebSocket per config entry, opened from this Home Assistant (no inbound
port needed). On connect and on every change the component sends the full
registry of exposed appliances, areas, and floors; the backend sends
`{"commands": [{"id", "type": "call_service", "domain", "service",
"entity_id", "data"}]}` and gets `{"type": "results", "results": [{"id",
"ok", "error"}]}` back with the same ids. A `get_state` command answers with
the entity's current `state` and `unit` (for exposed sensors) or `state` and
`battery` (for exposed vacuums). A call_service with `only_if_on` runs only on
an entity that is on right now; otherwise it answers
`{"ok": true, "skipped": true}`. A successful call_service also answers with
the entity's `state` right after the call.

Between registries, `{"type": "states", "states": [...]}` carries every change
of an exposed appliance's state, whoever made it (ADR-0036).

Air conditioners (ADR-0037) are the `climate` entities that can cool, with
temperatures in °C. Their switches (`Jet mode`, `Ionizer`) carry the air
conditioner they belong to in `parent`.

A WLED strip (ADR-0038) is one light with `strip`, whatever the number of its
segments; `set_strip` changes its effect, palette, speed and colour. See
`strips.py`.

The backend resolves what the user meant; this side only executes, and only
for entities that are still exposed to voice assistants and not in a security
domain — the first line of defence of ADR-0006.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
import math
from typing import Any

import aiohttp

from homeassistant.components.climate import (
    ATTR_CURRENT_TEMPERATURE,
    ATTR_HVAC_MODE,
    ATTR_HVAC_MODES,
    ATTR_MAX_TEMP,
    ATTR_MIN_TEMP,
    ATTR_TARGET_TEMP_STEP,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.components.homeassistant.exposed_entities import (
    async_listen_entity_updates,
    async_should_expose,
)
from homeassistant.components.light import ATTR_SUPPORTED_COLOR_MODES, ColorMode
from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_SUPPORTED_FEATURES,
    ATTR_TEMPERATURE,
    ATTR_UNIT_OF_MEASUREMENT,
    EVENT_STATE_CHANGED,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.config_entry_oauth2_flow import OAuth2TokenRequestError
from homeassistant.helpers.start import async_at_started

from .const import (
    ALLOWED_SERVICES,
    CONTROL_DOMAINS,
    READ_DOMAINS,
    SECURITY_DOMAINS,
    VACUUM_CAPABILITY_FEATURES,
)
from .oauth import ChannelAuthRevoked, OAuthChannelAuth, StaticChannelAuth
from .strips import InvalidStripData, MainNotExposed, Strip, find_strip, set_calls, strip_abilities, strip_now, switch_calls

_LOGGER = logging.getLogger(__name__)

# The voice assistant whose "expose" setting decides what the speaker sees.
ASSISTANT = "conversation"
HEARTBEAT_SECONDS = 30
SERVICE_TIMEOUT_SECONDS = 4
RECONNECT_MAX_SECONDS = 60
# Light colour modes that take an rgb_color.
COLOR_MODES = {ColorMode.HS, ColorMode.XY, ColorMode.RGB, ColorMode.RGBW, ColorMode.RGBWW}
# Light colour modes without a brightness.
PLAIN_LIGHT_MODES = {"onoff", "unknown"}
REGISTRY_DEBOUNCE_SECONDS = 1.0
# State changes are collected this long, counted from the first one.
STATES_DEBOUNCE_SECONDS = 0.5
# What this component can do, told in every registry.
FEATURES = ["states", "climate", "strip"]
# What a device with an air conditioner may have besides it: its parts.
PART_DOMAINS = {"switch", "light", "fan"}
# In the key or the name of a sensor that does not measure the room.
OUTDOOR_WORDS = ("outdoor", "outside", "outer", "exterior", "external", "наруж", "внешн", "улиц", "зовніш", "вулиц")
# Close codes of the voice backend: the token is no longer valid (expired
# after its hour, or revoked) / the account unlinked this hub.
CLOSE_TOKEN_INVALID = 4401
CLOSE_UNLINKED = 4403
VACUUM_SERVICE_FEATURES = dict(VACUUM_CAPABILITY_FEATURES)


class ChannelClient:
    """Keeps the channel up and serves the backend's commands."""

    def __init__(self, hass: HomeAssistant, url: str, auth: OAuthChannelAuth | StaticChannelAuth) -> None:
        self.hass = hass
        self.url = url
        self.auth = auth
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._unsubs: list = []
        self._resend: asyncio.TimerHandle | None = None
        # What the backend last heard, by entity: filled by a registry, so
        # nothing is sent before the first one of a connection.
        self._known: dict[str, dict[str, Any]] = {}
        # Battery sensor -> its vacuum: the sensor itself is never sent.
        self._battery_of: dict[str, str] = {}
        # What every exposed climate entity could do at the last registry, None
        # for one that was left out of it.
        self._climates: dict[str, dict[str, Any] | None] = {}
        # Every entity of a strip -> the light that stands for it, and what each
        # strip could do at the last registry.
        self._strip_of: dict[str, str] = {}
        self._strips: dict[str, tuple[Strip, dict[str, Any]]] = {}
        self._changed: set[str] = set()
        self._states_timer: asyncio.TimerHandle | None = None

    async def run(self) -> None:
        """Connect, serve, reconnect with backoff — until cancelled."""
        # The first snapshot waits for every integration to load: on a restart
        # the cloud ones (Tuya) add their entities late, and an early snapshot
        # would miss them until the next registry change.
        started = asyncio.Event()
        async_at_started(self.hass, lambda _: started.set())
        await started.wait()
        self._listen_for_changes()
        delay = 1
        session = async_get_clientsession(self.hass)
        try:
            while True:
                try:
                    token = await self.auth.access_token()
                    async with session.ws_connect(
                        self.url,
                        headers={"Authorization": f"Bearer {token}"},
                        heartbeat=HEARTBEAT_SECONDS,
                    ) as ws:
                        self._ws = ws
                        delay = 1
                        _LOGGER.info("Connected to the voice backend at %s", self.url)
                        await self._send_registry()
                        await self._serve(ws)
                        if ws.close_code in (CLOSE_TOKEN_INVALID, CLOSE_UNLINKED):
                            # Expired or revoked: reconnect at once with a
                            # refreshed token (a revoked link fails the refresh).
                            await self.auth.invalidate()
                            continue
                except ChannelAuthRevoked:
                    _LOGGER.warning("The AI Appliances account link was revoked; re-link the integration")
                    return
                except aiohttp.WSServerHandshakeError as err:
                    # A refusal before the socket opens carries no close code
                    # (the backend can't tell us "expired" from "down" here):
                    # refresh the token for the next attempt, with backoff.
                    _LOGGER.warning("Voice backend refused the channel (HTTP %s)", err.status)
                    await self.auth.invalidate()
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError, OAuth2TokenRequestError) as err:
                    _LOGGER.debug("Channel connection failed: %s", err)
                except Exception:  # noqa: BLE001 — a bug here must not end the channel for good
                    _LOGGER.exception("Channel failed; reconnecting")
                finally:
                    self._ws = None
                    self._forget_states()
                await asyncio.sleep(delay)
                delay = min(delay * 2, RECONNECT_MAX_SECONDS)
        finally:
            self._stop_listening()

    async def _serve(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                if msg.type in (aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSE):
                    break
                continue
            try:
                payload = msg.json()
            except ValueError:
                continue
            commands = payload.get("commands") if isinstance(payload, dict) else None
            if isinstance(commands, list):
                # Several commands of one turn (all lights in a room) run together.
                results = await asyncio.gather(*(self._execute(c) for c in commands))
                await ws.send_json({"type": "results", "results": list(results)})
        _LOGGER.info("Voice backend channel closed")

    async def _execute(self, command: Any) -> dict[str, Any]:
        command = command if isinstance(command, dict) else {}
        result: dict[str, Any] = {"id": command.get("id"), "ok": False}
        entity_id = str(command.get("entity_id") or "")
        domain = str(command.get("domain") or "")
        service = str(command.get("service") or "")
        if command.get("type") == "get_state":
            return self._read(command, result)
        if command.get("type") != "call_service":
            result["error"] = "unknown_command"
        elif "." not in entity_id or entity_id.split(".")[0] != domain or domain not in CONTROL_DOMAINS:
            result["error"] = "domain_not_allowed"
        elif service not in ALLOWED_SERVICES[domain]:
            result["error"] = "service_not_allowed"
        elif not async_should_expose(self.hass, ASSISTANT, entity_id):
            result["error"] = "not_exposed"
        elif domain == "light" and (strip := find_strip(self.hass, entity_id, self._exposed)) is not None:
            return await self._execute_strip(strip, service, command, result)
        elif service == "set_strip":
            result["error"] = "unsupported_feature"
        elif (
            domain != "vacuum"
            and command.get("only_if_on")
            and ((state := self.hass.states.get(entity_id)) is None or state.state != STATE_ON)
        ):
            # Recolours only the lights that are currently on; one that is
            # off (or offline) stays as it is. Checked at execution time
            # because registry states can be stale. Vacuums never report "on".
            result.update(ok=True, skipped=True)
        elif (state := self.hass.states.get(entity_id)) is None or state.state in (
            STATE_UNAVAILABLE,
            STATE_UNKNOWN,
        ):
            # HA skips an unavailable entity silently and the call still
            # "succeeds" — the speaker must not confirm what did not happen.
            result["error"] = "unavailable"
        else:
            if domain == "vacuum":
                data, err = self._vacuum_service_data(service, entity_id, state, command.get("data"))
                if err is not None:
                    result.update(err)
                    return result
            elif domain == "climate":
                service, data, error = self._climate_service(service, state, command.get("data"))
                if error is not None:
                    result["error"] = error
                    return result
            elif domain == "light":
                data = _light_data(command.get("data"))
            else:
                data = {}
            try:
                async with asyncio.timeout(SERVICE_TIMEOUT_SECONDS):
                    await self.hass.services.async_call(
                        domain, service, {"entity_id": entity_id, **(data or {})}, blocking=True
                    )
                result["ok"] = True
                if (after := self.hass.states.get(entity_id)) is not None:
                    result["state"] = after.state
                    if domain == "climate":
                        result.update(_climate_temperatures(after))
            except TimeoutError:
                result["error"] = "timeout"
            except Exception as err:  # noqa: BLE001 — any service failure is reported back
                _LOGGER.warning("Command %s.%s on %s failed: %s", domain, service, entity_id, err)
                result["error"] = "service_failed"
        return result

    def _exposed(self, entity_id: str) -> bool:
        return async_should_expose(self.hass, ASSISTANT, entity_id)

    async def _execute_strip(
        self, strip: Strip, service: str, command: dict[str, Any], result: dict[str, Any]
    ) -> dict[str, Any]:
        state = strip_now(self.hass, strip)["state"]
        if command.get("only_if_on") and state != STATE_ON:
            return {**result, "ok": True, "skipped": True}
        if state == STATE_UNAVAILABLE:
            return {**result, "error": "unavailable"}
        try:
            if service == "set_strip":
                calls = set_calls(self.hass, strip, command.get("data"))
            else:
                calls = switch_calls(self.hass, strip, service, _light_data(command.get("data")).get("brightness_pct"))
        except InvalidStripData:
            return {**result, "error": "invalid_data"}
        except MainNotExposed:
            return {**result, "error": "not_exposed"}
        try:
            async with asyncio.timeout(SERVICE_TIMEOUT_SECONDS):
                for domain, name, data in calls:
                    await self.hass.services.async_call(domain, name, data, blocking=True)
        except TimeoutError:
            return {**result, "error": "timeout"}
        except Exception as err:  # noqa: BLE001 — any service failure is reported back
            _LOGGER.warning("Command %s on the strip %s failed: %s", service, strip.entity_id, err)
            return {**result, "error": "service_failed"}
        return {**result, "ok": True, **strip_now(self.hass, strip)}

    def _climate_abilities(self, state: Any) -> dict[str, Any] | None:
        """What an air conditioner can do, as the registry tells it; None for
        a climate entity the speaker does not control (a radiator, °F)."""
        attrs = state.attributes or {}
        raw_modes = attrs.get(ATTR_HVAC_MODES)
        modes = [str(m) for m in raw_modes] if isinstance(raw_modes, (list, tuple)) else []
        if HVACMode.COOL not in modes or self.hass.config.units.temperature_unit != UnitOfTemperature.CELSIUS:
            return None
        return {
            "modes": [m for m in modes if m != HVACMode.OFF],
            "turn_on": _has_feature(attrs, ClimateEntityFeature.TURN_ON),
            "min_temp": _degrees(attrs.get(ATTR_MIN_TEMP)),
            "max_temp": _degrees(attrs.get(ATTR_MAX_TEMP)),
            "temp_step": _degrees(attrs.get(ATTR_TARGET_TEMP_STEP)) or 1.0,
        }

    def _climate_service(
        self, service: str, state: Any, raw_data: Any
    ) -> tuple[str, dict[str, Any], str | None]:
        """Check a climate call_service: (service to call, its data, error)."""
        abilities = self._climate_abilities(state)
        if abilities is None:
            return service, {}, "unsupported_feature"
        attrs = state.attributes or {}
        data = raw_data if isinstance(raw_data, Mapping) else {}
        if service == "turn_on":
            return service, {}, None if abilities["turn_on"] else "unsupported_feature"
        if service == "turn_off":
            if _has_feature(attrs, ClimateEntityFeature.TURN_OFF):
                return service, {}, None
            if HVACMode.OFF in attrs[ATTR_HVAC_MODES]:
                return "set_hvac_mode", {ATTR_HVAC_MODE: str(HVACMode.OFF)}, None
            return service, {}, "unsupported_feature"
        if service == "set_hvac_mode":
            mode = data.get("hvac_mode")
            if not isinstance(mode, str) or mode not in abilities["modes"]:
                return service, {}, "invalid_data"
            return service, {ATTR_HVAC_MODE: mode}, None
        value = _degrees(data.get("temperature"))
        low, high = abilities["min_temp"], abilities["max_temp"]
        if (
            value is None
            or not _has_feature(attrs, ClimateEntityFeature.TARGET_TEMPERATURE)
            or (low is not None and value < low)
            or (high is not None and value > high)
        ):
            return service, {}, "invalid_data"
        return service, {ATTR_TEMPERATURE: value}, None

    def _vacuum_service_data(
        self, service: str, entity_id: str, state: Any, raw_data: Any
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Pre-validate a vacuum call_service and return (service_data, error_fields)."""
        required_feature = VACUUM_SERVICE_FEATURES[service]
        attrs = state.attributes or {}
        features = attrs.get(ATTR_SUPPORTED_FEATURES, 0)
        if (
            isinstance(features, bool)
            or not isinstance(features, int)
            or features <= 0
            or not (features & required_feature)
        ):
            return None, {"error": "unsupported_feature"}
        if service != "clean_area":
            # Non-clean_area vacuum services take no extra parameters.
            return {}, None
        if not isinstance(raw_data, Mapping):
            return None, {"error": "invalid_data"}
        area_ids = raw_data.get("cleaning_area_id")
        if (
            not isinstance(area_ids, list)
            or len(area_ids) == 0
            or not all(isinstance(aid, str) and bool(aid.strip()) for aid in area_ids)
        ):
            return None, {"error": "invalid_data"}
        entities = er.async_get(self.hass)
        areas = ar.async_get(self.hass)
        cleanable = _vacuum_cleanable_area_ids(entities.async_get(entity_id), areas)
        if not cleanable:
            return None, {"error": "area_mapping_empty"}
        cleanable_set = set(cleanable)
        invalid_area_ids = list(dict.fromkeys(aid for aid in area_ids if aid not in cleanable_set))
        if invalid_area_ids:
            return None, {"error": "invalid_area", "invalid_area_ids": invalid_area_ids}
        return {"cleaning_area_id": list(area_ids)}, None

    def _read(self, command: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        """Current value of an exposed sensor or vacuum."""
        entity_id = str(command.get("entity_id") or "")
        domain = entity_id.split(".")[0]
        if "." not in entity_id or domain not in READ_DOMAINS | {"vacuum"}:
            result["error"] = "domain_not_allowed"
        elif not async_should_expose(self.hass, ASSISTANT, entity_id):
            result["error"] = "not_exposed"
        elif (state := self.hass.states.get(entity_id)) is None or state.state in (
            STATE_UNAVAILABLE,
            STATE_UNKNOWN,
        ):
            result["error"] = "unavailable"
        elif domain == "vacuum":
            result.update(ok=True, state=state.state, battery=self._read_vacuum_battery(entity_id, state))
        else:
            attrs = state.attributes or {}
            result.update(ok=True, state=state.state, unit=attrs.get(ATTR_UNIT_OF_MEASUREMENT) or "")
        return result

    def _read_vacuum_battery(self, entity_id: str, state: Any) -> int | None:
        """Resolve vacuum battery percent (0..100) from device sensor or legacy attribute."""
        for sensor_id in self._battery_sensors(entity_id):
            sensor_state = self.hass.states.get(sensor_id)
            parsed = _parse_battery_percent(sensor_state.state) if sensor_state is not None else None
            if parsed is not None:
                return parsed
        attrs = state.attributes or {}
        return _parse_battery_percent(attrs.get("battery_level"))

    def _battery_sensors(self, entity_id: str) -> list[str]:
        """Enabled battery sensors on the vacuum's own device."""
        entities = er.async_get(self.hass)
        entry = entities.async_get(entity_id)
        if entry is None or not entry.device_id:
            return []
        found = []
        for candidate in er.async_entries_for_device(entities, entry.device_id, include_disabled_entities=False):
            if candidate.disabled_by is not None:
                continue
            is_sensor = getattr(candidate, "domain", None) == "sensor" or candidate.entity_id.startswith("sensor.")
            if not is_sensor:
                continue
            device_class = candidate.device_class or candidate.original_device_class
            if device_class is None and (sensor_state := self.hass.states.get(candidate.entity_id)) is not None:
                device_class = (sensor_state.attributes or {}).get(ATTR_DEVICE_CLASS)
            if device_class == "battery":
                found.append(candidate.entity_id)
        return found

    @callback
    def registry(self) -> dict[str, Any]:
        """Exposed, user-facing appliances together with all hub areas and floors."""
        entities = er.async_get(self.hass)
        devices = dr.async_get(self.hass)
        areas_reg = ar.async_get(self.hass)
        floors_reg = fr.async_get(self.hass)
        areas = [
            {
                "area_id": area.id,
                "name": area.name,
                "aliases": sorted(a for a in (area.aliases or ()) if isinstance(a, str)),
                "floor_id": area.floor_id,
            }
            for area in areas_reg.async_list_areas()
        ]
        floors = [
            {
                "floor_id": floor.floor_id,
                "name": floor.name,
                "level": floor.level,
                "aliases": sorted(a for a in (floor.aliases or ()) if isinstance(a, str)),
            }
            for floor in floors_reg.async_list_floors()
        ]
        appliances = []
        climates: dict[str, dict[str, Any] | None] = {}
        devices_of: dict[str, tuple[str, Any]] = {}  # entity -> (its device, its registry entry)
        strips: dict[str, tuple[Strip, dict[str, Any]]] = {}
        for state in self.hass.states.async_all():
            domain = state.domain
            if domain in SECURITY_DOMAINS or domain not in CONTROL_DOMAINS | READ_DOMAINS:
                continue
            if not async_should_expose(self.hass, ASSISTANT, state.entity_id):
                continue
            entry = entities.async_get(state.entity_id)
            if entry is not None and (entry.entity_category is not None or entry.hidden_by is not None):
                continue
            abilities = None
            if domain == "climate":
                abilities = climates[state.entity_id] = self._climate_abilities(state)
                if abilities is None:
                    continue
            strip = find_strip(self.hass, state.entity_id, self._exposed) if domain == "light" else None
            if strip is not None and state.entity_id != strip.entity_id:
                continue
            raw_area_id = entry.area_id if entry else None
            if strip is not None and (device := devices.async_get(strip.device_id)) is not None and device.area_id:
                raw_area_id = device.area_id
            if raw_area_id is None and entry is not None and entry.device_id:
                device = devices.async_get(entry.device_id)
                raw_area_id = device.area_id if device else None
            area = areas_reg.async_get_area(raw_area_id) if raw_area_id else None
            floor = floors_reg.async_get_floor(area.floor_id) if area and area.floor_id else None
            attrs = state.attributes or {}
            item: dict[str, Any] = {
                "entity_id": state.entity_id,
                "name": state.name,
                # Aliases may hold a marker for "the entity's own name", not a string.
                "aliases": sorted(a for a in (entry.aliases or ()) if isinstance(a, str)) if entry else [],
                "area_id": area.id if area else None,
                "area": area.name if area else "",
                "floor": floor.name if floor else "",
                "state": state.state,
            }
            if domain == "light":
                modes = attrs.get(ATTR_SUPPORTED_COLOR_MODES) or []
                item["color"] = any(mode in COLOR_MODES for mode in modes)
                item["color_temp"] = ColorMode.COLOR_TEMP in modes
                item["brightness"] = any(mode not in PLAIN_LIGHT_MODES for mode in modes)
            elif domain in READ_DOMAINS:
                item["device_class"] = attrs.get(ATTR_DEVICE_CLASS) or ""
                item["unit"] = attrs.get(ATTR_UNIT_OF_MEASUREMENT) or ""
            elif domain == "vacuum":
                item["battery"] = self._read_vacuum_battery(state.entity_id, state)
                item["capabilities"] = _vacuum_capabilities(state)
                item["cleanable_area_ids"] = _vacuum_cleanable_area_ids(entry, areas_reg)
            elif abilities is not None:
                item.update(abilities, **_climate_temperatures(state))
            if strip is not None:
                able = strip_abilities(self.hass, strip)
                strips[strip.entity_id] = (strip, able)
                item.update(self._strip_item(strip, able, state, devices.async_get(strip.device_id)))
            if entry is not None and entry.device_id:
                devices_of[state.entity_id] = (entry.device_id, entry)
            appliances.append(item)
        self._climates = climates
        self._strips = strips
        self._strip_of = {member: lead for lead, (strip, _) in strips.items() for member in strip.members}
        _mark_parts(appliances, devices_of, devices)
        return {
            "type": "registry",
            "features": list(FEATURES),
            "appliances": appliances,
            "areas": areas,
            "floors": floors,
        }

    def _strip_item(self, strip: Strip, able: dict[str, Any], state: Any, device: Any) -> dict[str, Any]:
        """What a strip's registry item has different from a plain light's."""
        entities = er.async_get(self.hass)
        aliases: set[str] = set()
        for entity_id in strip.lights:
            if (entry := entities.async_get(entity_id)) is not None:
                aliases |= {a for a in entry.aliases or () if isinstance(a, str) and a}
                # A name the user gave to the light of the strip keeps working.
                if entity_id == strip.entity_id and entry.name:
                    aliases.add(entry.name)
        name = (device.name_by_user or device.name) if device is not None else None
        name = state.name if len(strip.lights) == 1 or not name else name
        now = strip_now(self.hass, strip)
        return {
            "name": name,
            "aliases": sorted(aliases - {name}),
            "state": now["state"],
            "brightness": True,
            "color_temp": False,
            "strip": {
                "audio": able["audio"], "effects": able["effects"], "palettes": able["palettes"],
                "brightness_pct": now["brightness_pct"], "segments": now["segments"],
            },
        }

    async def _send_registry(self) -> None:
        if self._ws is None or self._ws.closed:
            return
        payload = self.registry()
        # Before the send: a change during it must not be lost.
        self._known = {item["entity_id"]: _known_state(item) for item in payload["appliances"]}
        self._battery_of = {
            sensor_id: entity_id
            for entity_id in self._known if entity_id.startswith("vacuum.")
            for sensor_id in self._battery_sensors(entity_id)
        }
        await self._ws.send_json(payload)
        _LOGGER.debug(
            "Sent registry with %d appliances, %d areas, %d floors",
            len(payload["appliances"]),
            len(payload["areas"]),
            len(payload["floors"]),
        )

    @callback
    def _state_changed(self, event: Any) -> None:
        """Every state change of the home comes here: drop the others fast."""
        entity_id = event.data["entity_id"]
        entity_id = self._battery_of.get(entity_id, entity_id)
        entity_id = self._strip_of.get(entity_id, entity_id)
        if entity_id in self._strips:
            self._strip_changed(entity_id)
        if entity_id in self._climates:
            self._climate_changed(entity_id)
        if entity_id not in self._known:
            return
        self._changed.add(entity_id)
        if self._states_timer is None:
            self._states_timer = self.hass.loop.call_later(
                STATES_DEBOUNCE_SECONDS,
                lambda: self.hass.async_create_task(self._send_states()),
            )

    @callback
    def _climate_changed(self, entity_id: str) -> None:
        """Limits may depend on the mode, and a cloud air conditioner may learn
        its modes late: what it can do goes in a new registry."""
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        abilities = self._climate_abilities(state)
        if abilities != self._climates[entity_id]:
            self._climates[entity_id] = abilities
            self._schedule_resend()

    @callback
    def _strip_changed(self, entity_id: str) -> None:
        """Segments come and go in WLED, and new firmware brings new effects."""
        strip, known = self._strips[entity_id]
        if strip_now(self.hass, strip)["state"] == STATE_UNAVAILABLE:
            return  # away: what it can do is still the same
        able = strip_abilities(self.hass, strip)
        if able != known:
            self._strips[entity_id] = (strip, able)
            self._schedule_resend()

    async def _send_states(self) -> None:
        """What changed since the backend last heard; attributes alone do not count."""
        self._states_timer = None
        changed, self._changed = self._changed, set()
        if self._ws is None or self._ws.closed:
            return
        states = []
        for entity_id in sorted(changed & self._known.keys()):
            state = self.hass.states.get(entity_id)
            now: dict[str, Any] = {"state": state.state if state is not None else STATE_UNAVAILABLE}
            if entity_id.startswith("vacuum."):
                now["battery"] = self._read_vacuum_battery(entity_id, state) if state is not None else None
            elif entity_id.startswith("climate."):
                now.update(_climate_temperatures(state))
            elif entity_id in self._strips:
                now = strip_now(self.hass, self._strips[entity_id][0])
            if now != self._known[entity_id]:
                self._known[entity_id] = now
                states.append({"entity_id": entity_id, **now})
        if not states:
            return
        try:
            await self._ws.send_json({"type": "states", "states": states})
        except (aiohttp.ClientError, ConnectionError) as err:
            # The channel is closing; the next connection starts with a registry.
            _LOGGER.debug("States not sent: %s", err)

    @callback
    def _forget_states(self) -> None:
        self._known = {}
        self._battery_of = {}
        self._climates = {}
        self._strips = {}
        self._strip_of = {}
        self._changed = set()
        if self._states_timer is not None:
            self._states_timer.cancel()
            self._states_timer = None

    @callback
    def _schedule_resend(self, *_: Any) -> None:
        """Changes come in bursts (renaming an area touches many entities)."""
        if self._resend is not None:
            self._resend.cancel()
        self._resend = self.hass.loop.call_later(
            REGISTRY_DEBOUNCE_SECONDS,
            lambda: self.hass.async_create_task(self._send_registry()),
        )

    @callback
    def _listen_for_changes(self) -> None:
        bus = self.hass.bus
        self._unsubs = [
            async_listen_entity_updates(self.hass, ASSISTANT, self._schedule_resend),
            bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._schedule_resend),
            bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._schedule_resend),
            bus.async_listen(ar.EVENT_AREA_REGISTRY_UPDATED, self._schedule_resend),
            bus.async_listen(fr.EVENT_FLOOR_REGISTRY_UPDATED, self._schedule_resend),
            bus.async_listen(EVENT_STATE_CHANGED, self._state_changed),
        ]

    @callback
    def _stop_listening(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs = []
        if self._resend is not None:
            self._resend.cancel()
            self._resend = None
        self._forget_states()


def _known_state(item: Mapping[str, Any]) -> dict[str, Any]:
    """The live part of a registry item, as `states` sends it."""
    known = {key: item[key] for key in ("state", "battery", "target_temp", "current_temp") if key in item}
    if "strip" in item:
        known |= {key: item["strip"][key] for key in ("brightness_pct", "segments")}
    return known


def _degrees(raw: Any) -> float | None:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
        return None
    return float(raw)


def _has_feature(attrs: Mapping[str, Any], feature: int) -> bool:
    raw = attrs.get(ATTR_SUPPORTED_FEATURES, 0)
    return isinstance(raw, int) and not isinstance(raw, bool) and raw > 0 and bool(raw & feature)


def _climate_temperatures(state: Any) -> dict[str, float | None]:
    """The temperatures of an air conditioner now: set and measured."""
    attrs = (state.attributes or {}) if state is not None else {}
    can_set = _has_feature(attrs, ClimateEntityFeature.TARGET_TEMPERATURE)
    return {
        "target_temp": _degrees(attrs.get(ATTR_TEMPERATURE)) if can_set else None,
        "current_temp": _degrees(attrs.get(ATTR_CURRENT_TEMPERATURE)),
    }


def _mark_parts(
    appliances: list[dict[str, Any]], devices_of: dict[str, tuple[str, Any]], devices: dr.DeviceRegistry
) -> None:
    """`parent` and `part_name` for the switches of an air conditioner's device
    and for its own thermometer: the air conditioner shows that number itself.
    A device with several of them leaves it unclear whose part it is."""
    units: dict[str, list[str]] = {}
    for item in appliances:
        entity_id = item["entity_id"]
        if entity_id.startswith("climate.") and entity_id in devices_of:
            units.setdefault(devices_of[entity_id][0], []).append(entity_id)
    for item in appliances:
        if item["entity_id"] not in devices_of:
            continue
        device_id, entry = devices_of[item["entity_id"]]
        if item["entity_id"].split(".")[0] not in PART_DOMAINS and not _is_room_thermometer(item, entry):
            continue
        if len(units.get(device_id, ())) != 1:
            continue
        item["parent"] = units[device_id][0]
        item["part_name"] = _part_name(entry, devices.async_get(device_id)) or item["name"]


def _is_room_thermometer(item: dict[str, Any], entry: Any) -> bool:
    if item.get("device_class") != "temperature":
        return False
    names = (item["entity_id"], item["name"], entry.original_name, getattr(entry, "translation_key", None))
    return not any(word in str(name or "").lower() for name in names for word in OUTDOOR_WORDS)


def _part_name(entry: Any, device: Any) -> str:
    """The entity's own name; older integrations put the device's name before it."""
    name = (entry.original_name or "").strip()
    for device_name in (device.name_by_user, device.name) if device is not None else ():
        if device_name and name.lower().startswith(device_name.lower() + " "):
            return name[len(device_name):].strip()
    return name


def _vacuum_capabilities(state: Any) -> list[str]:
    """Return supported v1 vacuum action names in fixed contract order."""
    attrs = state.attributes or {}
    raw = attrs.get(ATTR_SUPPORTED_FEATURES, 0)
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        return []
    return [name for name, bit in VACUUM_CAPABILITY_FEATURES if raw & bit]


def _vacuum_cleanable_area_ids(entry: Any, areas: ar.AreaRegistry) -> list[str]:
    """Return live HA area_ids mapped to non-empty segments on a vacuum entry."""
    if entry is None or not isinstance(entry.options, Mapping):
        return []
    vacuum_opts = entry.options.get("vacuum")
    if not isinstance(vacuum_opts, Mapping):
        return []
    area_mapping = vacuum_opts.get("area_mapping")
    if not isinstance(area_mapping, Mapping):
        return []
    cleanable: list[str] = []
    for area_id, segments in area_mapping.items():
        if not isinstance(area_id, str) or not area_id:
            continue
        if not isinstance(segments, (list, tuple, set)) or len(segments) == 0:
            continue
        if areas.async_get_area(area_id) is None:
            continue
        cleanable.append(area_id)
    return cleanable


def _parse_battery_percent(raw: Any) -> int | None:
    """Parse a battery reading into a rounded 0..100 integer, or None if invalid."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, str):
        text = raw.strip()
        if not text or text.lower() in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        try:
            value = float(text)
        except ValueError:
            return None
    elif isinstance(raw, (int, float)):
        value = float(raw)
    else:
        return None
    if not math.isfinite(value):
        return None
    rounded = round(value)
    if 0 <= rounded <= 100:
        return rounded
    return None


def _light_data(raw: Any) -> dict[str, Any]:
    """The light.turn_on fields the backend may set: a brightness percent,
    an rgb colour and a colour temperature, checked — anything else is dropped."""
    raw = raw if isinstance(raw, dict) else {}
    data: dict[str, Any] = {}
    pct = raw.get("brightness_pct")
    if isinstance(pct, int) and 0 <= pct <= 100:
        data["brightness_pct"] = pct
    rgb = raw.get("rgb_color")
    if isinstance(rgb, list) and len(rgb) == 3 and all(isinstance(c, int) and 0 <= c <= 255 for c in rgb):
        data["rgb_color"] = rgb
    kelvin = raw.get("color_temp_kelvin")
    if isinstance(kelvin, int) and 1500 <= kelvin <= 10000:
        data["color_temp_kelvin"] = kelvin
    return data
