"""Config flow for Stern Insider Connected integration."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .api import SternAuthenticationError, SternConnectionError, SternInsiderConnectedAPI
from .const import (
    CONF_REFRESH_TOKEN,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    SITE_URL,
)

_LOGGER = logging.getLogger(__name__)

TOKEN_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_REFRESH_TOKEN): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)

# Passed as placeholders because translations may not contain URLs or code.
TOKEN_PLACEHOLDERS = {
    "login_url": SITE_URL,
    "snippet": (
        "copy(JSON.parse(localStorage.getItem(Object.keys(localStorage)"
        ".find(k => k.startsWith('user:')))).refresh_token)"
    ),
}


class SternInsiderConnectedConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Stern Insider Connected."""

    VERSION = 2

    async def _async_sign_in(
        self, user_input: dict[str, Any], errors: dict[str, str]
    ) -> SternInsiderConnectedAPI | None:
        """Use the pasted token, returning the client or filling in errors."""
        api = SternInsiderConnectedAPI(
            refresh_token=user_input[CONF_REFRESH_TOKEN].strip().strip("\"'"),
            session=async_create_clientsession(self.hass, cookie_jar=aiohttp.DummyCookieJar()),
        )
        try:
            await api.authenticate()
        except SternAuthenticationError as err:
            _LOGGER.warning("Stern sign-in failed: %s", err)
            errors["base"] = "invalid_auth"
        except SternConnectionError as err:
            _LOGGER.error("Could not complete Stern sign-in: %s", err)
            errors["base"] = "cannot_connect"
        except Exception:
            _LOGGER.exception("Unexpected exception")
            errors["base"] = "unknown"
        else:
            return api
        return None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None and (api := await self._async_sign_in(user_input, errors)):
            if api.account_id:
                await self.async_set_unique_id(api.account_id)
                self._abort_if_unique_id_configured()
            # Store the replacement token: the pasted one has now been used.
            return self.async_create_entry(
                title="Stern Insider Connected",
                data={CONF_REFRESH_TOKEN: api.refresh_token},
            )

        return self.async_show_form(
            step_id="user",
            data_schema=TOKEN_SCHEMA,
            errors=errors,
            description_placeholders=TOKEN_PLACEHOLDERS,
        )

    async def async_step_reauth(self, _entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Handle reauthentication."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reauthentication confirmation."""
        errors: dict[str, str] = {}

        if user_input is not None and (api := await self._async_sign_in(user_input, errors)):
            entry = self._get_reauth_entry()
            if api.account_id:
                existing = await self.async_set_unique_id(api.account_id)
                if entry.unique_id is not None:
                    self._abort_if_unique_id_mismatch(reason="wrong_account")
                elif existing is not None:
                    return self.async_abort(reason="already_configured")
            return self.async_update_reload_and_abort(
                entry,
                unique_id=api.account_id or entry.unique_id,
                data={CONF_REFRESH_TOKEN: api.refresh_token},
            )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=TOKEN_SCHEMA,
            errors=errors,
            description_placeholders=TOKEN_PLACEHOLDERS,
        )

    @staticmethod
    @callback
    def async_get_options_flow(_config_entry: ConfigEntry) -> OptionsFlow:
        """Get the options flow for this handler."""
        return SternInsiderConnectedOptionsFlow()


class SternInsiderConnectedOptionsFlow(OptionsFlowWithReload):
    """Handle options flow for Stern Insider Connected."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current_interval = self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=current_interval,
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                    ),
                }
            ),
        )
