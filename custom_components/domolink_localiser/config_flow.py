"""Multi-account ConfigFlow & OptionsFlow for DomoLink Localiser."""
from __future__ import annotations

import secrets
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback

from .const import (
    CONF_APPLE_2FA_CODE,
    CONF_APPLE_ID,
    CONF_APPLE_PASSWORD,
    CONF_APPROACHING_KM,
    CONF_APPROACHING_MIN,
    CONF_ENABLE_GEOCODING,
    CONF_ENABLE_OSRM_ETA,
    CONF_GOOGLE_AAS_TOKEN,
    CONF_GOOGLE_EMAIL,
    CONF_INCLUDE_PERSONS,
    CONF_INCLUDE_TRACKERS,
    CONF_LEFT_BEHIND_M,
    CONF_LOW_BATTERY_PCT,
    CONF_NOTIFY_SERVICE,
    CONF_SHOW_SIDEBAR,
    CONF_SOURCE_TYPE,
    CONF_WEBHOOK_TOKEN,
    DEFAULT_APPROACHING_KM,
    DEFAULT_APPROACHING_MIN,
    DEFAULT_ENABLE_GEOCODING,
    DEFAULT_ENABLE_OSRM_ETA,
    DEFAULT_LEFT_BEHIND_M,
    DEFAULT_LOW_BATTERY_PCT,
    DEFAULT_SHOW_SIDEBAR,
    DOMAIN,
    SOURCE_AIRTAG_WEBHOOK,
    SOURCE_APPLE_ICLOUD,
    SOURCE_GOOGLE_FIND,
    SOURCE_HA_BRIDGE,
    SOURCE_LABELS,
)
from .providers import (
    ProviderAuthError,
    ProviderConnectionError,
    ProviderTwoFactorRequired,
)
from .providers.apple_icloud import (
    AppleICloudProvider,
    discover_existing_ha_apple_accounts,
)


class DomoLinkLocaliserConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle multi-account setup for DomoLink Localiser."""

    VERSION = 1

    def __init__(self) -> None:
        self._source_type: str = SOURCE_HA_BRIDGE
        self._apple_provider: AppleICloudProvider | None = None
        self._pending_data: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Step 1: Choose source (HA Bridge, Apple iCloud, Google Find Hub, AirTag Webhook)."""
        if user_input is not None:
            self._source_type = user_input[CONF_SOURCE_TYPE]
            if self._source_type == SOURCE_APPLE_ICLOUD:
                return await self.async_step_apple()
            if self._source_type == SOURCE_GOOGLE_FIND:
                return await self.async_step_google()
            if self._source_type == SOURCE_AIRTAG_WEBHOOK:
                return await self.async_step_airtag()
            return await self.async_step_ha_bridge()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_SOURCE_TYPE, default=SOURCE_HA_BRIDGE): vol.In(SOURCE_LABELS)}
            ),
        )

    async def async_step_ha_bridge(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="DomoLink Localiser — Pont Home Assistant",
                data={CONF_SOURCE_TYPE: SOURCE_HA_BRIDGE, **user_input},
            )
        return self.async_show_form(
            step_id="ha_bridge",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_INCLUDE_PERSONS, default=True): bool,
                    vol.Optional(CONF_INCLUDE_TRACKERS, default=True): bool,
                    vol.Optional(CONF_NOTIFY_SERVICE, default=""): str,
                    vol.Optional(CONF_SHOW_SIDEBAR, default=DEFAULT_SHOW_SIDEBAR): bool,
                }
            ),
        )

    async def async_step_apple(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        existing = await self.hass.async_add_executor_job(
            discover_existing_ha_apple_accounts, self.hass
        )
        existing_map = {a["apple_id"]: a for a in existing}

        if user_input is not None:
            chosen_existing = str(user_input.get("existing_account") or "")
            if chosen_existing and chosen_existing in existing_map:
                acct = existing_map[chosen_existing]
                apple_id = acct["apple_id"]
                password = acct["password"] or str(user_input.get(CONF_APPLE_PASSWORD) or "")
                cookie_dir = acct.get("cookie_dir") or ""
            else:
                apple_id = str(user_input.get(CONF_APPLE_ID) or "").strip()
                password = str(user_input.get(CONF_APPLE_PASSWORD) or "")
                cookie_dir = ""

            if not apple_id or not password:
                errors["base"] = "invalid_auth"
            else:
                data = {
                    CONF_SOURCE_TYPE: SOURCE_APPLE_ICLOUD,
                    CONF_APPLE_ID: apple_id,
                    CONF_APPLE_PASSWORD: password,
                    CONF_NOTIFY_SERVICE: user_input.get(CONF_NOTIFY_SERVICE, ""),
                    "cookie_dir": cookie_dir,
                }
                self._pending_data = data
                self._apple_provider = AppleICloudProvider(self.hass, "config_flow", data)
                try:
                    sess = await self._apple_provider.async_authenticate()
                    return self.async_create_entry(
                        title=f"Apple Localiser ({apple_id})",
                        data={**data, **sess},
                    )
                except ProviderTwoFactorRequired:
                    return await self.async_step_apple_2fa()
                except ProviderAuthError:
                    errors["base"] = "invalid_auth"
                except ProviderConnectionError:
                    errors["base"] = "cannot_connect"

        schema: dict[Any, Any] = {}
        if existing:
            choices = {"": "— Saisir un nouveau compte Apple —"}
            for a in existing:
                choices[a["apple_id"]] = a["label"]
            schema[vol.Optional("existing_account", default=existing[0]["apple_id"])] = vol.In(choices)
            schema[vol.Optional(CONF_APPLE_ID, default="")] = str
            schema[vol.Optional(CONF_APPLE_PASSWORD, default="")] = str
        else:
            schema[vol.Required(CONF_APPLE_ID)] = str
            schema[vol.Required(CONF_APPLE_PASSWORD)] = str
        schema[vol.Optional(CONF_NOTIFY_SERVICE, default="")] = str

        return self.async_show_form(
            step_id="apple",
            data_schema=vol.Schema(schema),
            errors=errors,
        )

    async def async_step_apple_2fa(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None and self._apple_provider is not None:
            try:
                sess = await self._apple_provider.async_authenticate(
                    twofa_code=user_input[CONF_APPLE_2FA_CODE]
                )
                return self.async_create_entry(
                    title=f"Apple Localiser ({self._pending_data.get(CONF_APPLE_ID, 'Apple')})",
                    data={**self._pending_data, **sess},
                )
            except ProviderAuthError:
                errors["base"] = "invalid_2fa"
            except ProviderConnectionError:
                errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="apple_2fa",
            data_schema=vol.Schema({vol.Required(CONF_APPLE_2FA_CODE): str}),
            errors=errors,
        )

    async def async_step_google(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            label = user_input.get(CONF_GOOGLE_EMAIL) or "Google Find Hub"
            return self.async_create_entry(
                title=f"Google Localiser ({label})",
                data={CONF_SOURCE_TYPE: SOURCE_GOOGLE_FIND, **user_input},
            )
        return self.async_show_form(
            step_id="google",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_GOOGLE_EMAIL, default=""): str,
                    vol.Optional(CONF_GOOGLE_AAS_TOKEN, default=""): str,
                    vol.Optional(CONF_NOTIFY_SERVICE, default=""): str,
                }
            ),
        )

    async def async_step_airtag(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            tok = str(user_input.get(CONF_WEBHOOK_TOKEN) or "").strip() or secrets.token_urlsafe(24)
            return self.async_create_entry(
                title="AirTags & Objets Find My (Webhook)",
                data={
                    CONF_SOURCE_TYPE: SOURCE_AIRTAG_WEBHOOK,
                    CONF_WEBHOOK_TOKEN: tok,
                    CONF_NOTIFY_SERVICE: user_input.get(CONF_NOTIFY_SERVICE, ""),
                },
            )
        suggested_tok = secrets.token_urlsafe(24)
        return self.async_show_form(
            step_id="airtag",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_WEBHOOK_TOKEN, default=suggested_tok): str,
                    vol.Optional(CONF_NOTIFY_SERVICE, default=""): str,
                }
            ),
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> DomoLinkLocaliserOptionsFlow:
        return DomoLinkLocaliserOptionsFlow(config_entry)


class DomoLinkLocaliserOptionsFlow(config_entries.OptionsFlow):
    """Options for DomoLink Localiser (smart tracking thresholds, alerts & sidebar)."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        cur = {**self._config_entry.data, **self._config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_APPROACHING_KM, default=float(cur.get(CONF_APPROACHING_KM, DEFAULT_APPROACHING_KM))): vol.All(vol.Coerce(float), vol.Range(min=0.2, max=20.0)),
                    vol.Optional(CONF_APPROACHING_MIN, default=int(cur.get(CONF_APPROACHING_MIN, DEFAULT_APPROACHING_MIN))): vol.All(vol.Coerce(int), vol.Range(min=1, max=60)),
                    vol.Optional(CONF_LEFT_BEHIND_M, default=int(cur.get(CONF_LEFT_BEHIND_M, DEFAULT_LEFT_BEHIND_M))): vol.All(vol.Coerce(int), vol.Range(min=50, max=2000)),
                    vol.Optional(CONF_LOW_BATTERY_PCT, default=int(cur.get(CONF_LOW_BATTERY_PCT, DEFAULT_LOW_BATTERY_PCT))): vol.All(vol.Coerce(int), vol.Range(min=5, max=40)),
                    vol.Optional(CONF_NOTIFY_SERVICE, default=str(cur.get(CONF_NOTIFY_SERVICE, "") or "")): str,
                    vol.Optional(CONF_ENABLE_GEOCODING, default=bool(cur.get(CONF_ENABLE_GEOCODING, DEFAULT_ENABLE_GEOCODING))): bool,
                    vol.Optional(CONF_ENABLE_OSRM_ETA, default=bool(cur.get(CONF_ENABLE_OSRM_ETA, DEFAULT_ENABLE_OSRM_ETA))): bool,
                    vol.Optional(CONF_SHOW_SIDEBAR, default=bool(cur.get(CONF_SHOW_SIDEBAR, DEFAULT_SHOW_SIDEBAR))): bool,
                }
            ),
        )
