"""Button platform for DomoLink Localiser (Play Sound & Force Locate)."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import DomoLinkLocaliserCoordinator
from .device_tracker import make_device_info
from .models import TrackedEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DomoLinkLocaliserCoordinator = hass.data[DOMAIN]["coordinators"][entry.entry_id]
    known: set[str] = set()

    @callback
    def _sync() -> None:
        new_ents: list[ButtonEntity] = []
        for uid, ent in (coordinator.data or {}).items():
            if f"{uid}_locate" not in known:
                known.add(f"{uid}_locate")
                new_ents.append(DomoLinkForceLocateButton(coordinator, uid, ent))
            if ent.supports_play_sound and f"{uid}_sound" not in known:
                known.add(f"{uid}_sound")
                new_ents.append(DomoLinkPlaySoundButton(coordinator, uid, ent))
        if new_ents:
            async_add_entities(new_ents)

    _sync()
    entry.async_on_unload(coordinator.async_add_listener(_sync))


class DomoLinkForceLocateButton(
    CoordinatorEntity[DomoLinkLocaliserCoordinator], ButtonEntity
):
    """Trigger immediate location refresh."""

    _attr_has_entity_name = True
    _attr_name = "Forcer la localisation"
    _attr_icon = "mdi:crosshairs-gps"

    def __init__(
        self,
        coordinator: DomoLinkLocaliserCoordinator,
        uid: str,
        initial: TrackedEntity,
    ) -> None:
        super().__init__(coordinator)
        self._uid = uid
        self._attr_unique_id = f"{uid}_force_locate"
        self._attr_device_info = make_device_info(initial)

    async def async_press(self) -> None:
        await self.coordinator.async_request_refresh()


class DomoLinkPlaySoundButton(
    CoordinatorEntity[DomoLinkLocaliserCoordinator], ButtonEntity
):
    """Ring the device via Apple Find My / Google Find Hub / Companion App."""

    _attr_has_entity_name = True
    _attr_name = "Faire sonner"
    _attr_icon = "mdi:bell-ring-outline"

    def __init__(
        self,
        coordinator: DomoLinkLocaliserCoordinator,
        uid: str,
        initial: TrackedEntity,
    ) -> None:
        super().__init__(coordinator)
        self._uid = uid
        self._native_id = initial.native_id
        self._attr_unique_id = f"{uid}_play_sound"
        self._attr_device_info = make_device_info(initial)

    async def async_press(self) -> None:
        await self.coordinator.provider.async_play_sound(self._native_id)
