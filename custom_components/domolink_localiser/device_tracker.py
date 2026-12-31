"""Device Tracker platform for DomoLink Localiser."""
from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import SourceType
from homeassistant.components.device_tracker.config_entry import TrackerEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, VERSION
from .coordinator import DomoLinkLocaliserCoordinator
from .models import TrackedEntity


def make_device_info(ent: TrackedEntity) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, ent.uid)},
        name=ent.name,
        manufacturer=ent.ecosystem.upper(),
        model=ent.device_model or ent.category,
        sw_version=VERSION,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DomoLinkLocaliserCoordinator = hass.data[DOMAIN]["coordinators"][entry.entry_id]
    known: set[str] = set()

    @callback
    def _sync() -> None:
        new_ents: list[DomoLinkTrackerEntity] = []
        for uid, ent in (coordinator.data or {}).items():
            if uid in known:
                continue
            known.add(uid)
            new_ents.append(DomoLinkTrackerEntity(coordinator, uid, ent))
        if new_ents:
            async_add_entities(new_ents)

    _sync()
    entry.async_on_unload(coordinator.async_add_listener(_sync))


class DomoLinkTrackerEntity(CoordinatorEntity[DomoLinkLocaliserCoordinator], TrackerEntity):
    """Unified GPS / Wi-Fi / BLE TrackerEntity replacing iCloud3 trackers."""

    _attr_has_entity_name = True
    _attr_name = None

    def __init__(
        self,
        coordinator: DomoLinkLocaliserCoordinator,
        uid: str,
        initial: TrackedEntity,
    ) -> None:
        super().__init__(coordinator)
        self._uid = uid
        self._attr_unique_id = f"{uid}_tracker"
        self._attr_device_info = make_device_info(initial)
        self._attr_icon = initial.icon

    def _ent(self) -> TrackedEntity | None:
        return (self.coordinator.data or {}).get(self._uid)

    @property
    def source_type(self) -> SourceType:
        return SourceType.GPS

    @property
    def latitude(self) -> float | None:
        e = self._ent()
        return None if (e is None or e.is_private) else e.latitude

    @property
    def longitude(self) -> float | None:
        e = self._ent()
        return None if (e is None or e.is_private) else e.longitude

    @property
    def location_accuracy(self) -> int:
        e = self._ent()
        return int(round(e.accuracy)) if (e and e.accuracy is not None) else 0

    @property
    def location_name(self) -> str | None:
        e = self._ent()
        if e is None:
            return None
        if e.zone in ("home", "not_home"):
            return e.zone
        return e.zone if e.zone != "unknown" else None

    @property
    def battery_level(self) -> int | None:
        e = self._ent()
        return e.battery_pct if e else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        e = self._ent()
        if e is None:
            return {}
        return {
            "ecosystem": e.ecosystem,
            "category": e.category,
            "distance_home_km": e.distance_home_km,
            "eta_home_min": e.eta_home_min,
            "direction": e.direction,
            "address": "Mode Privé" if e.is_private else e.address,
            "speed_kmh": e.speed_kmh,
            "is_driving": e.is_driving,
            "daily_distance_km": e.daily_distance_km,
            "parked_address": e.parked_address,
            "fused_sources": e.fused_sources,
        }
