"""Config flow and options flow for the AI Appliances integration.

Linking is OAuth (ADR-0006 Phase 2): Home Assistant sends the user to the AI
Appliances consent page, the backend issues the tokens for the hub link.
Reauth runs the same flow — after a revoked link, and to move a Phase 1
developer-token entry onto a real account link.

After OAuth completes, the flow runs the room-linking wizard (ADR-0027 §4)
when Home Assistant has at least one area, prefilling matches suggested by the
backend. Network/HTTP failures in the wizard are logged and skipped so entry
creation and reauth never break.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers.config_entry_oauth2_flow import (
    AbstractOAuth2FlowHandler,
    OAuth2TokenRequestError,
    OAuth2TokenRequestReauthError,
)

from .const import CONF_BACKEND_URL, DEFAULT_BACKEND_URL, DOMAIN
from .oauth import async_register_implementation
from .room_links import (
    RoomLinksApiError,
    RoomLinksFormState,
    async_save_room_links,
    async_suggest_room_links,
    collect_ha_areas_and_floors,
)

_LOGGER = logging.getLogger(__name__)


class AiAppliancesConfigFlow(AbstractOAuth2FlowHandler, domain=DOMAIN):
    """Link Home Assistant to an AI Appliances account."""

    DOMAIN = DOMAIN
    VERSION = 1

    _oauth_data: dict[str, Any] | None = None
    _room_links_state: RoomLinksFormState | None = None

    @property
    def logger(self) -> logging.Logger:
        return _LOGGER

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        async_register_implementation(self.hass)
        return await super().async_step_user(user_input)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="reauth_confirm")
        return await self.async_step_user()

    async def async_oauth_create_entry(self, data: dict[str, Any]) -> ConfigFlowResult:
        """Continue from OAuth to the room-linking wizard (ADR-0027 #6)."""
        self._oauth_data = dict(data)
        self._room_links_state = None

        access_token = self._oauth_access_token()
        if not access_token:
            _LOGGER.warning("Skipping room-linking step: OAuth response has no access_token")
            return self._async_finish_oauth_entry()

        areas, floors = collect_ha_areas_and_floors(self.hass)
        if not areas:
            _LOGGER.debug("Skipping room-linking step: Home Assistant has no areas")
            return self._async_finish_oauth_entry()

        try:
            suggest = await async_suggest_room_links(self.hass, access_token, areas, floors)
        except RoomLinksApiError as err:
            _LOGGER.warning("Skipping room-linking step after backend error: %s", err)
            return self._async_finish_oauth_entry()

        self._room_links_state = RoomLinksFormState.from_suggest_response(
            suggest,
            areas,
            floors,
            prefill_suggestions=True,
        )
        return await self.async_step_room_links()

    async def async_step_room_links(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Link AI Appliances home rooms to Home Assistant areas."""
        state = self._room_links_state
        if state is None:
            return self._async_finish_oauth_entry()

        if user_input is None:
            return self.async_show_form(
                step_id="room_links",
                data_schema=state.build_schema(self.hass),
                description_placeholders=state.description_placeholders,
            )

        links, create_from_areas, errors = state.validate_and_build_payload(user_input)
        if errors:
            return self.async_show_form(
                step_id="room_links",
                data_schema=state.build_schema(self.hass, user_input),
                errors=errors,
                description_placeholders=state.description_placeholders,
            )

        access_token = self._oauth_access_token()
        if not access_token:
            _LOGGER.warning("Skipping room-linking save: missing OAuth access_token")
            return self._async_finish_oauth_entry()

        try:
            await async_save_room_links(self.hass, access_token, links, create_from_areas)
        except RoomLinksApiError as err:
            if err.is_validation_error:
                return self.async_show_form(
                    step_id="room_links",
                    data_schema=state.build_schema(self.hass, user_input),
                    errors=state.errors_from_422(err.body),
                    description_placeholders=state.description_placeholders,
                )
            _LOGGER.warning("Skipping room-linking save after backend error: %s", err)

        return self._async_finish_oauth_entry()

    def _oauth_access_token(self) -> str | None:
        if not isinstance(self._oauth_data, Mapping):
            return None
        token = self._oauth_data.get("token")
        if not isinstance(token, Mapping):
            return None
        access = token.get("access_token")
        return access if isinstance(access, str) and access.strip() else None

    def _async_finish_oauth_entry(self) -> ConfigFlowResult:
        """Finalize ConfigEntry creation or reauth update."""
        assert self._oauth_data is not None
        if self.source == SOURCE_REAUTH:
            # Replaces the data wholesale: neither a developer token nor a
            # Phase 1 channel url survives the move to the account link (a
            # self-hosted backend is set in the options).
            return self.async_update_reload_and_abort(self._get_reauth_entry(), data=self._oauth_data)
        return self.async_create_entry(title="AI Appliances", data=self._oauth_data)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> AiAppliancesOptionsFlow:
        return AiAppliancesOptionsFlow()


class AiAppliancesOptionsFlow(OptionsFlowWithReload):
    """Options menu: room links and self-hosted voice backend address."""

    _room_links_state: RoomLinksFormState | None = None

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the native options menu (ADR-0027 #7)."""
        return self.async_show_menu(
            step_id="init",
            menu_options=["room_links", "backend_url"],
        )

    async def async_step_room_links(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit saved room links (prefilled strictly from linkedAreaId, not suggestedAreaId)."""
        if user_input is None:
            if "token" not in self.config_entry.data:
                return self.async_abort(reason="reauth_required")

            areas, floors = collect_ha_areas_and_floors(self.hass)
            if not areas:
                return self.async_abort(reason="no_areas")

            try:
                access_token = await self._async_get_access_token()
            except OAuth2TokenRequestReauthError:
                return self.async_abort(reason="reauth_required")
            except (OAuth2TokenRequestError, aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
                _LOGGER.warning("Failed to refresh OAuth token for room links: %s", err)
                return self.async_abort(reason="cannot_connect")

            try:
                suggest = await async_suggest_room_links(self.hass, access_token, areas, floors)
            except RoomLinksApiError as err:
                if err.is_auth_error:
                    return self.async_abort(reason="reauth_required")
                _LOGGER.warning("Failed to load room links in options flow: %s", err)
                return self.async_abort(reason="cannot_connect")

            self._room_links_state = RoomLinksFormState.from_suggest_response(
                suggest,
                areas,
                floors,
                prefill_suggestions=False,
            )
            return self.async_show_form(
                step_id="room_links",
                data_schema=self._room_links_state.build_schema(self.hass),
                description_placeholders=self._room_links_state.description_placeholders,
            )

        state = self._room_links_state
        if state is None:
            return self.async_abort(reason="cannot_connect")

        links, create_from_areas, errors = state.validate_and_build_payload(user_input)
        if errors:
            return self.async_show_form(
                step_id="room_links",
                data_schema=state.build_schema(self.hass, user_input),
                errors=errors,
                description_placeholders=state.description_placeholders,
            )

        try:
            access_token = await self._async_get_access_token()
        except OAuth2TokenRequestReauthError:
            return self.async_abort(reason="reauth_required")
        except (OAuth2TokenRequestError, aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            _LOGGER.warning("Failed to refresh OAuth token before saving room links: %s", err)
            return self.async_show_form(
                step_id="room_links",
                data_schema=state.build_schema(self.hass, user_input),
                errors={"base": "cannot_connect"},
                description_placeholders=state.description_placeholders,
            )

        try:
            await async_save_room_links(self.hass, access_token, links, create_from_areas)
        except RoomLinksApiError as err:
            if err.is_validation_error:
                return self.async_show_form(
                    step_id="room_links",
                    data_schema=state.build_schema(self.hass, user_input),
                    errors=state.errors_from_422(err.body),
                    description_placeholders=state.description_placeholders,
                )
            if err.is_auth_error:
                return self.async_abort(reason="reauth_required")
            _LOGGER.warning("Failed to save room links in options flow: %s", err)
            return self.async_show_form(
                step_id="room_links",
                data_schema=state.build_schema(self.hass, user_input),
                errors={"base": "cannot_connect"},
                description_placeholders=state.description_placeholders,
            )

        return self.async_create_entry(data=dict(self.config_entry.options))

    async def async_step_backend_url(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Configure a self-hosted voice backend channel URL."""
        if user_input is not None:
            return self.async_create_entry(
                data={**self.config_entry.options, CONF_BACKEND_URL: user_input[CONF_BACKEND_URL]}
            )
        current = self.config_entry.options.get(CONF_BACKEND_URL) or DEFAULT_BACKEND_URL
        schema = vol.Schema({vol.Required(CONF_BACKEND_URL, default=current): str})
        return self.async_show_form(step_id="backend_url", data_schema=schema)

    async def _async_get_access_token(self) -> str:
        """Return a valid OAuth access token for the current config entry."""
        async_register_implementation(self.hass)
        implementation = await config_entry_oauth2_flow.async_get_config_entry_implementation(
            self.hass, self.config_entry
        )
        session = config_entry_oauth2_flow.OAuth2Session(self.hass, self.config_entry, implementation)
        await session.async_ensure_token_valid()
        access = session.token.get("access_token")
        if not isinstance(access, str) or not access.strip():
            raise OAuth2TokenRequestReauthError("Missing OAuth access token")
        return access
