"""Binary sensor platform for DomoLink Localiser (approaching home, driving, left behind, low battery)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import DomoLinkLocaliserCoordinator
from .device_tracker import make_device_info
from .models import TrackedEntity


@dataclass(frozen=True, kw_only=True)
class LocaliserBinaryDesc(BinarySensorEntityDescription):
    value_fn: Callable[[TrackedEntity], bool]


BINARY_DESCS: tuple[LocaliserBinaryDesc, ...] = (
    LocaliserBinaryDesc(
        key="approaching_home",
        name="En approche du domicile",
        icon="mdi:home-import-outline",
        value_fn=lambda e: e.approaching_home,
    ),
    LocaliserBinaryDesc(
        key="is_driving",
        name="En déplacement / Conduite",
        device_class=BinarySensorDeviceClass.MOVING,
        icon="mdi:car",
        value_fn=lambda e: e.is_driving,
    ),
    LocaliserBinaryDesc(
        key="left_behind",
        name="Alerte objet oublié",
        device_class=BinarySensorDeviceClass.PROBLEM,
        icon="mdi:alert-circle-outline",
        value_fn=lambda e: e.left_behind_alert,
    ),
    LocaliserBinaryDesc(
        key="low_battery_away",
        name="Batterie faible hors domicile",
        device_class=BinarySensorDeviceClass.BATTERY,
        value_fn=lambda e: e.low_battery_away,
    ),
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
        new_ents: list[DomoLinkLocaliserBinarySensor] = []
        for uid, ent in (coordinator.data or {}).items():
            for desc in BINARY_DESCS:
                k = f"{uid}_{desc.key}"
                if k in known:
                    continue
                known.add(k)
                new_ents.append(DomoLinkLocaliserBinarySensor(coordinator, uid, ent, desc))
        if new_ents:
            async_add_entities(new_ents)

    _sync()
    entry.async_on_unload(coordinator.async_add_listener(_sync))


class DomoLinkLocaliserBinarySensor(
    CoordinatorEntity[DomoLinkLocaliserCoordinator], BinarySensorEntity
):
    """Smart alert / state binary sensor."""

    _attr_has_entity_name = True
    entity_description: LocaliserBinaryDesc

    def __init__(
        self,
        coordinator: DomoLinkLocaliserCoordinator,
        uid: str,
        initial: TrackedEntity,
        desc: LocaliserBinaryDesc,
    ) -> None:
        super().__init__(coordinator)
        self._uid = uid
        self.entity_description = desc
        self._attr_unique_id = f"{uid}_{desc.key}"
        self._attr_device_info = make_device_info(initial)

    @property
    def is_on(self) -> bool:
        ent = (self.coordinator.data or {}).get(self._uid)
        return bool(self.entity_description.value_fn(ent)) if ent else False
