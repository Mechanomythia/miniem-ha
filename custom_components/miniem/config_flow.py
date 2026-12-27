"""Set-up: paste the Firebase service account key that may send to the launcher.

Afterwards *Configure* connects a device that has a camera: it makes a long-lived access
token and shows it with the address as one QR code.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import voluptuous as vol
from yarl import URL

from homeassistant.auth.models import TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.http import current_request
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.selector import (
    QrCodeSelector,
    QrCodeSelectorConfig,
    QrErrorCorrectionLevel,
    TextSelector,
    TextSelectorConfig,
)

from .const import CONF_ADDRESS, CONF_NAME, CONF_SERVICE_ACCOUNT, DEFAULT_NAME, DOMAIN, TOKEN_LIFESPAN_DAYS
from .fcm import FcmClient, ServiceAccountError, parse_service_account

SCHEMA = vol.Schema(
    {vol.Required(CONF_SERVICE_ACCOUNT): TextSelector(TextSelectorConfig(multiline=True))}
)


def _default_address(hass: HomeAssistant) -> str:
    """The address a device reaches from anywhere, when Home Assistant knows one."""
    try:
        return get_url(hass, allow_internal=True, prefer_external=True, require_ssl=True)
    except NoURLAvailableError:
        return ""


def _server(text: str) -> str | None:
    """The server an address names, without its path. The token travels with every request, so only https."""
    text = text.strip()
    try:
        url = URL(text if "://" in text else f"https://{text}")
        if url.scheme != "https" or not url.host or any(char.isspace() for char in text):
            return None
        return str(url.origin())
    except ValueError:
        return None


class MiniemConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> ConnectDeviceFlow:
        return ConnectDeviceFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                account = parse_service_account(user_input[CONF_SERVICE_ACCOUNT])
                # Prove the key works before storing it: a bad key would otherwise only
                # show up as pushes that never arrive.
                await FcmClient(async_get_clientsession(self.hass), account).access_token()
            except ServiceAccountError as err:
                errors["base"] = "token_refused" if str(err).startswith("token_refused") else str(err)
            except Exception:  # noqa: BLE001
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(
                    title=f"Miniem ({account['project_id']})",
                    data={CONF_SERVICE_ACCOUNT: account},
                )
        return self.async_show_form(step_id="user", data_schema=SCHEMA, errors=errors)


class ConnectDeviceFlow(OptionsFlow):
    """Configure: a QR code with this Home Assistant's address and a token made for the device."""

    _code: str = ""
    _name: str = ""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            server = _server(user_input[CONF_ADDRESS])
            request = current_request.get()
            user = request.get("hass_user") if request else None
            if server is None:
                errors[CONF_ADDRESS] = "bad_address"
            elif not name:
                errors[CONF_NAME] = "no_name"
            elif user is None:
                errors["base"] = "no_user"
            elif any(
                token.client_name == name and token.token_type == TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN
                for token in user.refresh_tokens.values()
            ):
                errors[CONF_NAME] = "name_taken"
            else:
                # The token acts as whoever is signed in, as one made on the profile page does,
                # and is listed and deleted there under this name.
                refresh = await self.hass.auth.async_create_refresh_token(
                    user,
                    client_name=name,
                    token_type=TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN,
                    access_token_expiration=timedelta(days=TOKEN_LIFESPAN_DAYS),
                )
                self._name = name
                self._code = f"{server} {self.hass.auth.async_create_access_token(refresh)}"
                return await self.async_step_scan()
        kept = user_input or {CONF_ADDRESS: _default_address(self.hass), CONF_NAME: DEFAULT_NAME}
        schema = vol.Schema(
            {
                vol.Required(CONF_ADDRESS, default=kept[CONF_ADDRESS]): str,
                vol.Required(CONF_NAME, default=kept[CONF_NAME]): str,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)

    async def async_step_scan(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            # Nothing is kept: the code is gone with this dialog.
            return self.async_create_entry(data=dict(self.config_entry.options))
        code = QrCodeSelector(
            QrCodeSelectorConfig(data=self._code, scale=5, error_correction_level=QrErrorCorrectionLevel.LOW)
        )
        return self.async_show_form(
            step_id="scan",
            data_schema=vol.Schema({vol.Optional("code"): code}),
            description_placeholders={"name": self._name},
        )
