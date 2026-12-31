"""Sensor platform for DomoLink Localiser (distance, ETA, direction, address, battery, daily km)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfLength, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import DomoLinkLocaliserCoordinator
from .device_tracker import make_device_info
from .models import TrackedEntity


@dataclass(frozen=True, kw_only=True)
class LocaliserSensorDesc(SensorEntityDescription):
    value_fn: Callable[[TrackedEntity], Any]
    exists_fn: Callable[[TrackedEntity], bool] = lambda _e: True


SENSOR_DESCS: tuple[LocaliserSensorDesc, ...] = (
    LocaliserSensorDesc(
        key="distance_home",
        name="Distance domicile",
        icon="mdi:map-marker-distance",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda e: e.distance_home_km,
    ),
    LocaliserSensorDesc(
        key="eta_home",
        name="Temps de trajet domicile",
        icon="mdi:clock-fast",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda e: e.eta_home_min,
    ),
    LocaliserSensorDesc(
        key="direction",
        name="Direction",
        icon="mdi:compass-outline",
        value_fn=lambda e: e.direction,
    ),
    LocaliserSensorDesc(
        key="address",
        name="Adresse",
        icon="mdi:map-marker-outline",
        value_fn=lambda e: "Mode Privé" if e.is_private else (e.address or e.zone),
    ),
    LocaliserSensorDesc(
        key="battery",
        name="Batterie",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        exists_fn=lambda e: e.battery_pct is not None,
        value_fn=lambda e: e.battery_pct,
    ),
    LocaliserSensorDesc(
        key="daily_distance",
        name="Distance du jour",
        icon="mdi:counter",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda e: e.daily_distance_km,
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
        new_ents: list[DomoLinkLocaliserSensor] = []
        for uid, ent in (coordinator.data or {}).items():
            for desc in SENSOR_DESCS:
                if not desc.exists_fn(ent):
                    continue
                k = f"{uid}_{desc.key}"
                if k in known:
                    continue
                known.add(k)
                new_ents.append(DomoLinkLocaliserSensor(coordinator, uid, ent, desc))
        if new_ents:
            async_add_entities(new_ents)

    _sync()
    entry.async_on_unload(coordinator.async_add_listener(_sync))


class DomoLinkLocaliserSensor(CoordinatorEntity[DomoLinkLocaliserCoordinator], SensorEntity):
    """Telemetry sensor for a tracked person, device or item."""

    _attr_has_entity_name = True
    entity_description: LocaliserSensorDesc

    def __init__(
        self,
        coordinator: DomoLinkLocaliserCoordinator,
        uid: str,
        initial: TrackedEntity,
        desc: LocaliserSensorDesc,
    ) -> None:
        super().__init__(coordinator)
        self._uid = uid
        self.entity_description = desc
        self._attr_unique_id = f"{uid}_{desc.key}"
        self._attr_device_info = make_device_info(initial)

    @property
    def native_value(self) -> Any:
        ent = (self.coordinator.data or {}).get(self._uid)
        if ent is None:
            return None
        return self.entity_description.value_fn(ent)
