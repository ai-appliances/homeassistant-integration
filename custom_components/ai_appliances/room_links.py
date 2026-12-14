"""Backend API client and form helpers for linking Home Assistant areas to home rooms (ADR-0027 §4)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
import logging
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, floor_registry as fr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import API_BASE_URL, CONF_CREATE_FROM_AREAS, UNLINKED_AREA_VALUE

_LOGGER = logging.getLogger(__name__)

API_TIMEOUT_SECONDS = 10
_MAX_AREA_ID_LEN = 128
_MAX_NAME_LEN = 200
_MAX_CREATE_NAME_LEN = 100

_UNLINKED_LABELS: dict[str, str] = {
    "en": "Do not link",
    "ru": "Не связывать",
    "ro": "Nu lega",
}

_MISSING_AREA_LABELS: dict[str, str] = {
    "en": "not found in Home Assistant",
    "ru": "не найдена в Home Assistant",
    "ro": "negăsită în Home Assistant",
}


class RoomLinksApiError(Exception):
    """Raised when the backend room-links API fails or returns an error status."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        body: Any = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.body = body

    @property
    def is_auth_error(self) -> bool:
        return self.status in (401, 403)

    @property
    def is_validation_error(self) -> bool:
        return self.status == 422


def _language_code(hass: HomeAssistant) -> str:
    """Return the primary 2-letter HA UI language code (defaults to 'en')."""
    config = getattr(hass, "config", None)
    raw = getattr(config, "language", None)
    if not isinstance(raw, str) or not raw.strip():
        return "en"
    return raw.strip().split("-", 1)[0].split("_", 1)[0].lower()


def unlinked_option_label(hass: HomeAssistant) -> str:
    """Localized label for the 'Do not link' dropdown sentinel."""
    return _UNLINKED_LABELS.get(_language_code(hass), _UNLINKED_LABELS["en"])


def missing_area_suffix(hass: HomeAssistant) -> str:
    """Localized suffix for a linked HA area_id that no longer exists in HA."""
    return _MISSING_AREA_LABELS.get(_language_code(hass), _MISSING_AREA_LABELS["en"])


def collect_ha_areas_and_floors(hass: HomeAssistant) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read live HA areas and floors into the camelCase format of POST /api/hub/room-links/suggest."""
    areas_reg = ar.async_get(hass)
    floors_reg = fr.async_get(hass)

    floors: list[dict[str, Any]] = []
    for floor in floors_reg.async_list_floors():
        floor_id = (floor.floor_id or "").strip() if isinstance(floor.floor_id, str) else ""
        name = (floor.name or "").strip() if isinstance(floor.name, str) else ""
        if not floor_id or not name:
            continue
        level = floor.level if isinstance(floor.level, int) and not isinstance(floor.level, bool) else None
        aliases = sorted(
            a.strip()[:_MAX_NAME_LEN]
            for a in (floor.aliases or ())
            if isinstance(a, str) and a.strip()
        )
        floors.append(
            {
                "floorId": floor_id[:_MAX_AREA_ID_LEN],
                "name": name[:_MAX_NAME_LEN],
                "level": level,
                "aliases": aliases,
            }
        )

    areas: list[dict[str, Any]] = []
    for area in areas_reg.async_list_areas():
        area_id = (area.id or "").strip() if isinstance(area.id, str) else ""
        name = (area.name or "").strip() if isinstance(area.name, str) else ""
        if not area_id or not name:
            continue
        raw_floor_id = area.floor_id.strip()[:_MAX_AREA_ID_LEN] if isinstance(area.floor_id, str) and area.floor_id.strip() else None
        aliases = sorted(
            a.strip()[:_MAX_NAME_LEN]
            for a in (area.aliases or ())
            if isinstance(a, str) and a.strip()
        )
        areas.append(
            {
                "areaId": area_id[:_MAX_AREA_ID_LEN],
                "name": name[:_MAX_NAME_LEN],
                "aliases": aliases,
                "floorId": raw_floor_id,
            }
        )

    return areas, floors


async def _async_request_json(
    hass: HomeAssistant,
    method: str,
    url: str,
    access_token: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Perform an authenticated JSON request to the AI Appliances backend."""
    session = async_get_clientsession(hass)
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }
    try:
        async with asyncio.timeout(API_TIMEOUT_SECONDS):
            async with session.request(method, url, json=payload, headers=headers) as resp:
                status = resp.status
                body: Any = None
                try:
                    body = await resp.json(content_type=None)
                except Exception:  # noqa: BLE001 — non-JSON error body must still surface status
                    body = None
                if status < 200 or status >= 300:
                    raise RoomLinksApiError(
                        f"{method} {url} returned HTTP {status}",
                        status=status,
                        body=body,
                    )
                if not isinstance(body, dict):
                    raise RoomLinksApiError(
                        f"{method} {url} returned a non-object JSON payload",
                        status=status,
                        body=body,
                    )
                return body
    except RoomLinksApiError:
        raise
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
        raise RoomLinksApiError(f"{method} {url} failed: {err}") from err


async def async_suggest_room_links(
    hass: HomeAssistant,
    access_token: str,
    areas: list[dict[str, Any]],
    floors: list[dict[str, Any]],
    *,
    api_base_url: str = API_BASE_URL,
) -> dict[str, Any]:
    """Fetch home rooms and deterministic auto-match suggestions from the backend."""
    url = f"{api_base_url.rstrip('/')}/hub/room-links/suggest"
    return await _async_request_json(
        hass,
        "POST",
        url,
        access_token,
        {"areas": areas, "floors": floors},
    )


async def async_save_room_links(
    hass: HomeAssistant,
    access_token: str,
    links: list[dict[str, Any]],
    create_from_areas: list[dict[str, Any]],
    *,
    api_base_url: str = API_BASE_URL,
) -> dict[str, Any]:
    """Save room links and optionally create new rooms from unmatched HA areas."""
    url = f"{api_base_url.rstrip('/')}/hub/room-links"
    return await _async_request_json(
        hass,
        "PUT",
        url,
        access_token,
        {"links": links, "createFromAreas": create_from_areas},
    )


def _format_area_label(area: Mapping[str, Any], floor_by_id: Mapping[str, Mapping[str, Any]]) -> str:
    """Display label for an HA area, including its floor name when assigned."""
    name = str(area.get("name") or area.get("areaId") or "")
    floor_id = area.get("floorId")
    floor = floor_by_id.get(floor_id) if isinstance(floor_id, str) else None
    if floor and floor.get("name"):
        return f"{name} ({floor['name']})"
    return name


def _build_room_field_entries(rooms: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Assign each room a unique, human-readable form field key."""
    used_keys: set[str] = {CONF_CREATE_FROM_AREAS}
    entries: list[tuple[str, dict[str, Any]]] = []
    for room in rooms:
        room_id = room.get("id")
        if not isinstance(room_id, int) or isinstance(room_id, bool) or room_id <= 0:
            continue
        name = str(room.get("name") or f"Room {room_id}").strip() or f"Room {room_id}"
        floor_name = room.get("floorName")
        base_key = f"{name} ({floor_name.strip()})" if isinstance(floor_name, str) and floor_name.strip() else name
        key = base_key
        if key in used_keys:
            key = f"{base_key} #{room_id}"
        suffix = 2
        while key in used_keys:
            key = f"{base_key} #{room_id}-{suffix}"
            suffix += 1
        used_keys.add(key)
        entries.append((key, room))
    return entries


@dataclass
class RoomLinksFormState:
    """State for a single room-links step in config_flow, reauth, or options_flow."""

    home_name: str
    rooms: list[dict[str, Any]]
    live_areas: list[dict[str, Any]]
    live_floors: list[dict[str, Any]]
    room_fields: list[tuple[str, dict[str, Any]]]
    prefill_suggestions: bool

    @classmethod
    def from_suggest_response(
        cls,
        suggest: Mapping[str, Any],
        live_areas: list[dict[str, Any]],
        live_floors: list[dict[str, Any]],
        *,
        prefill_suggestions: bool,
    ) -> RoomLinksFormState:
        raw_home = suggest.get("homeName")
        home_name = raw_home.strip() if isinstance(raw_home, str) and raw_home.strip() else "AI Appliances"
        raw_rooms = suggest.get("rooms")
        rooms = [r for r in raw_rooms if isinstance(r, dict)] if isinstance(raw_rooms, list) else []
        room_fields = _build_room_field_entries(rooms)
        return cls(
            home_name=home_name,
            rooms=rooms,
            live_areas=live_areas,
            live_floors=live_floors,
            room_fields=room_fields,
            prefill_suggestions=prefill_suggestions,
        )

    @property
    def description_placeholders(self) -> dict[str, str]:
        return {"home_name": self.home_name}

    def build_schema(
        self,
        hass: HomeAssistant,
        user_input: Mapping[str, Any] | None = None,
    ) -> vol.Schema:
        """Build the Voluptuous schema with one dropdown per home room + create_from_areas."""
        floor_by_id = {f["floorId"]: f for f in self.live_floors}
        live_area_ids = {a["areaId"] for a in self.live_areas}
        base_area_options: list[SelectOptionDict] = [
            SelectOptionDict(value=a["areaId"], label=_format_area_label(a, floor_by_id))
            for a in self.live_areas
        ]
        unlinked_opt = SelectOptionDict(value=UNLINKED_AREA_VALUE, label=unlinked_option_label(hass))

        schema_dict: dict[Any, Any] = {}
        for field_key, room in self.room_fields:
            room_options: list[SelectOptionDict] = [unlinked_opt, *base_area_options]
            if user_input is not None:
                raw_selected = user_input.get(field_key)
                default_val = (
                    raw_selected
                    if isinstance(raw_selected, str) and raw_selected.strip()
                    else UNLINKED_AREA_VALUE
                )
            elif self.prefill_suggestions:
                suggested = room.get("suggestedAreaId")
                default_val = (
                    suggested
                    if isinstance(suggested, str) and suggested in live_area_ids
                    else UNLINKED_AREA_VALUE
                )
            else:
                linked = room.get("linkedAreaId")
                default_val = (
                    linked
                    if isinstance(linked, str) and linked.strip()
                    else UNLINKED_AREA_VALUE
                )

            # In options_flow, preserve a link to an area that disappeared in HA
            # so editing other rooms does not silently drop it (ADR-0027 #5).
            missing_linked_id: str | None = None
            if not self.prefill_suggestions:
                linked_raw = room.get("linkedAreaId")
                if isinstance(linked_raw, str) and linked_raw.strip() and linked_raw not in live_area_ids:
                    missing_linked_id = linked_raw
                    room_options.append(
                        SelectOptionDict(
                            value=missing_linked_id,
                            label=f"{missing_linked_id} ({missing_area_suffix(hass)})",
                        )
                    )

            valid_values = live_area_ids | ({missing_linked_id} if missing_linked_id else set())
            if default_val != UNLINKED_AREA_VALUE and default_val not in valid_values:
                default_val = UNLINKED_AREA_VALUE

            schema_dict[vol.Required(field_key, default=default_val)] = SelectSelector(
                SelectSelectorConfig(
                    options=room_options,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            )

        if base_area_options:
            if user_input is not None:
                raw_create = user_input.get(CONF_CREATE_FROM_AREAS)
                create_default = (
                    [aid for aid in raw_create if isinstance(aid, str) and aid in live_area_ids]
                    if isinstance(raw_create, list)
                    else []
                )
            elif self.prefill_suggestions and len(self.room_fields) == 0:
                create_default = [a["areaId"] for a in self.live_areas]
            else:
                create_default = []

            schema_dict[vol.Optional(CONF_CREATE_FROM_AREAS, default=create_default)] = SelectSelector(
                SelectSelectorConfig(
                    options=base_area_options,
                    multiple=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            )

        return vol.Schema(schema_dict)

    def validate_and_build_payload(
        self,
        user_input: Mapping[str, Any],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, str]]:
        """Validate 1:1 area uniqueness and build the PUT /api/hub/room-links payload."""
        errors: dict[str, str] = {}
        links: list[dict[str, Any]] = []
        area_owners: dict[str, list[str]] = {}

        for field_key, room in self.room_fields:
            raw_val = user_input.get(field_key)
            if not isinstance(raw_val, str):
                continue
            area_id = raw_val.strip()
            if not area_id or area_id == UNLINKED_AREA_VALUE:
                continue
            area_owners.setdefault(area_id, []).append(field_key)
            links.append({"roomId": room["id"], "haAreaId": area_id})

        raw_create = user_input.get(CONF_CREATE_FROM_AREAS)
        selected_create_ids: list[str] = []
        if isinstance(raw_create, list):
            for item in raw_create:
                if isinstance(item, str):
                    aid = item.strip()
                    if aid and aid != UNLINKED_AREA_VALUE and aid not in selected_create_ids:
                        selected_create_ids.append(aid)

        for aid in selected_create_ids:
            area_owners.setdefault(aid, []).append(CONF_CREATE_FROM_AREAS)

        for owners in area_owners.values():
            if len(owners) > 1:
                errors["base"] = "duplicate_area"
                for owner_field in owners:
                    errors[owner_field] = "duplicate_area"

        if errors:
            return [], [], errors

        area_by_id = {a["areaId"]: a for a in self.live_areas}
        floor_by_id = {f["floorId"]: f for f in self.live_floors}
        create_from_areas: list[dict[str, Any]] = []
        for aid in selected_create_ids:
            area = area_by_id.get(aid)
            if area is None:
                continue
            floor_id = area.get("floorId")
            floor = floor_by_id.get(floor_id) if isinstance(floor_id, str) else None
            floor_level = floor.get("level") if floor else None
            floor_name_raw = floor.get("name") if floor else None
            floor_name = (
                floor_name_raw.strip()[:_MAX_CREATE_NAME_LEN]
                if isinstance(floor_name_raw, str) and floor_name_raw.strip()
                else None
            )
            create_from_areas.append(
                {
                    "haAreaId": aid[:_MAX_AREA_ID_LEN],
                    "name": str(area["name"]).strip()[:_MAX_CREATE_NAME_LEN],
                    "floorLevel": floor_level if isinstance(floor_level, int) and not isinstance(floor_level, bool) else None,
                    "floorName": floor_name,
                }
            )

        return links, create_from_areas, {}

    def errors_from_422(self, body: Any) -> dict[str, str]:
        """Map a backend 422 JSON error payload onto HA form error keys."""
        raw_errors = body.get("errors") if isinstance(body, Mapping) else None
        if not isinstance(raw_errors, list):
            return {"base": "validation_failed"}

        form_errors: dict[str, str] = {}
        has_unique = False
        for item in raw_errors:
            if not isinstance(item, Mapping):
                continue
            rule = item.get("rule")
            field = item.get("field")
            if rule == "unique":
                has_unique = True
                if field == "createFromAreas":
                    form_errors[CONF_CREATE_FROM_AREAS] = "duplicate_area"

        form_errors["base"] = "duplicate_area" if has_unique else "validation_failed"
        return form_errors
