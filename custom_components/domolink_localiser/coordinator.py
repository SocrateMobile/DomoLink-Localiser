"""DataUpdateCoordinator & global registry for DomoLink Localiser."""
from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_SOURCE_TYPE,
    DOMAIN,
    POLL_NORMAL_S,
    SOURCE_AIRTAG_WEBHOOK,
    SOURCE_APPLE_ICLOUD,
    SOURCE_GOOGLE_FIND,
    SOURCE_HA_BRIDGE,
    STORAGE_KEY_STATE,
    STORAGE_VERSION,
)
from .models import TrackedEntity
from .providers import (
    BaseLocationProvider,
    ProviderAuthError,
    ProviderConnectionError,
    ProviderTwoFactorRequired,
)
from .providers.airtag_webhook import AirTagWebhookProvider
from .providers.apple_icloud import AppleICloudProvider
from .providers.google_find import GoogleFindHubProvider
from .providers.ha_bridge import HABridgeProvider
from .tracking_engine import SmartTrackingEngine

_LOGGER = logging.getLogger(__name__)


def _build_provider(
    hass: HomeAssistant, entry: ConfigEntry
) -> BaseLocationProvider:
    src = str(entry.data.get(CONF_SOURCE_TYPE) or SOURCE_HA_BRIDGE)
    cfg = {**entry.data, **entry.options}
    if src == SOURCE_APPLE_ICLOUD:
        return AppleICloudProvider(hass, entry.entry_id, cfg)
    if src == SOURCE_GOOGLE_FIND:
        return GoogleFindHubProvider(hass, entry.entry_id, cfg)
    if src == SOURCE_AIRTAG_WEBHOOK:
        return AirTagWebhookProvider(hass, entry.entry_id, cfg)
    return HABridgeProvider(hass, entry.entry_id, cfg)


class DomoLinkLocaliserCoordinator(DataUpdateCoordinator[dict[str, TrackedEntity]]):
    """Coordinates one DomoLink Localiser account/source with adaptive polling."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        engine: SmartTrackingEngine,
    ) -> None:
        self.entry = entry
        self.engine = engine
        self.source_type = str(entry.data.get(CONF_SOURCE_TYPE) or SOURCE_HA_BRIDGE)
        self.provider: BaseLocationProvider = _build_provider(hass, entry)
        self._airtag_store: Store | None = None
        if isinstance(self.provider, AirTagWebhookProvider):
            try:
                self._airtag_store = Store(
                    hass, STORAGE_VERSION, f"{DOMAIN}_airtags_{entry.entry_id}"
                )
            except Exception:
                self._airtag_store = None

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(seconds=POLL_NORMAL_S),
        )

    async def async_load_airtags(self) -> None:
        if isinstance(self.provider, AirTagWebhookProvider) and self._airtag_store is not None:
            try:
                loaded = await self._airtag_store.async_load()
                self.provider.load_items(loaded)
            except Exception:
                pass

    async def async_save_airtags(self) -> None:
        if isinstance(self.provider, AirTagWebhookProvider) and self._airtag_store is not None:
            try:
                await self._airtag_store.async_save(self.provider.export_items())
            except Exception:
                pass

    async def _async_update_data(self) -> dict[str, TrackedEntity]:
        try:
            raw_entities = await self.provider.async_fetch_entities()
        except (ProviderAuthError, ProviderTwoFactorRequired) as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except ProviderConnectionError as err:
            raise UpdateFailed(str(err)) from err

        opts = {**self.entry.data, **self.entry.options}
        enriched, next_poll_s = await self.engine.enrich_entities(raw_entities, opts)
        # Apply adaptive polling interval
        if self.source_type == SOURCE_HA_BRIDGE:
            self.update_interval = timedelta(seconds=min(60, next_poll_s))
        else:
            self.update_interval = timedelta(seconds=next_poll_s)

        # Persist engine state if dirty
        state_store = self.hass.data.get(DOMAIN, {}).get("state_store")
        if state_store is not None and self.engine.dirty:
            try:
                await state_store.async_save(self.engine.export_state())
            except Exception:
                pass

        return {e.uid: e for e in enriched}


async def async_get_shared_engine(hass: HomeAssistant) -> SmartTrackingEngine:
    """Return singleton SmartTrackingEngine backed by HA Store."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if "engine" in domain_data:
        return domain_data["engine"]
    engine = SmartTrackingEngine(hass)
    try:
        store = Store(hass, STORAGE_VERSION, STORAGE_KEY_STATE)
        domain_data["state_store"] = store
        loaded = await store.async_load()
        engine.load_state(loaded)
    except Exception:
        pass
    domain_data["engine"] = engine
    return engine
