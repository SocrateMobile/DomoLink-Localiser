"""Unit tests for DomoLink Localiser (tracking engine, providers, AirTag webhook & platforms)."""
from __future__ import annotations

import asyncio
from enum import StrEnum
from pathlib import Path
import sys
import types
from typing import Any
from unittest.mock import AsyncMock, MagicMock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _install_ha_stubs() -> None:
    if "homeassistant" in sys.modules:
        return

    ha = types.ModuleType("homeassistant")
    sys.modules["homeassistant"] = ha

    const = types.ModuleType("homeassistant.const")
    const.PERCENTAGE = "%"
    const.UnitOfLength = type("UnitOfLength", (), {"KILOMETERS": "km"})
    const.UnitOfTime = type("UnitOfTime", (), {"MINUTES": "min"})
    sys.modules["homeassistant.const"] = const

    core = types.ModuleType("homeassistant.core")

    class HomeAssistant:
        def __init__(self) -> None:
            self.data: dict[str, Any] = {}
            self.config = type("Cfg", (), {"latitude": 48.97, "longitude": 2.31, "location_name": "Domicile"})()
            self.bus = MagicMock()
            self.bus.async_fire = MagicMock()
            self.services = MagicMock()
            self.services.async_call = AsyncMock()
            self.services.has_service = MagicMock(return_value=False)
            self.services.async_register = MagicMock()
            self.states = MagicMock()
            self.states.get = MagicMock(return_value=None)
            self.states.async_all = MagicMock(return_value=[])
            self.http = MagicMock()
            self.http.async_register_static_paths = AsyncMock()
            self.http.register_view = MagicMock()
            self.config_entries = MagicMock()
            self.config_entries.async_forward_entry_setups = AsyncMock()
            self.config_entries.async_unload_platforms = AsyncMock(return_value=True)
            self.config_entries.async_reload = AsyncMock()
            self.config_entries.async_update_entry = MagicMock()

    core.HomeAssistant = HomeAssistant
    core.ServiceCall = MagicMock
    core.callback = lambda fn: fn
    sys.modules["homeassistant.core"] = core

    exc = types.ModuleType("homeassistant.exceptions")
    exc.ConfigEntryAuthFailed = type("ConfigEntryAuthFailed", (Exception,), {})
    sys.modules["homeassistant.exceptions"] = exc

    ce = types.ModuleType("homeassistant.config_entries")
    ce.ConfigEntry = type("ConfigEntry", (), {"entry_id": "e1", "data": {}, "options": {}})
    ce.ConfigFlow = type("ConfigFlow", (), {"__init_subclass__": classmethod(lambda cls, **kw: None)})
    ce.ConfigFlowResult = dict
    ce.OptionsFlow = type("OptionsFlow", (), {})
    sys.modules["homeassistant.config_entries"] = ce

    helpers = types.ModuleType("homeassistant.helpers")
    sys.modules["homeassistant.helpers"] = helpers

    for sub in ("aiohttp_client", "device_registry", "entity_platform", "storage", "update_coordinator"):
        m = types.ModuleType(f"homeassistant.helpers.{sub}")
        sys.modules[f"homeassistant.helpers.{sub}"] = m

    sys.modules["homeassistant.helpers.aiohttp_client"].async_get_clientsession = MagicMock()
    sys.modules["homeassistant.helpers.device_registry"].DeviceInfo = dict
    sys.modules["homeassistant.helpers.entity_platform"].AddEntitiesCallback = Any

    class _Store:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            pass
        async def async_load(self) -> Any:
            return None
        async def async_save(self, _d: Any) -> None:
            pass

    sys.modules["homeassistant.helpers.storage"].Store = _Store

    class _DUC:
        def __class_getitem__(cls, _item: Any) -> Any:
            return cls
        def __init__(self, hass: Any, logger: Any, *, name: str, update_interval: Any = None) -> None:
            self.hass = hass
            self.data: Any = None
            self.update_interval = update_interval
        def async_add_listener(self, cb: Any) -> Any:
            return lambda: None

    class _CE:
        def __class_getitem__(cls, _item: Any) -> Any:
            return cls
        def __init__(self, coordinator: Any) -> None:
            self.coordinator = coordinator

    sys.modules["homeassistant.helpers.update_coordinator"].DataUpdateCoordinator = _DUC
    sys.modules["homeassistant.helpers.update_coordinator"].CoordinatorEntity = _CE
    sys.modules["homeassistant.helpers.update_coordinator"].UpdateFailed = type("UpdateFailed", (Exception,), {})

    comp = types.ModuleType("homeassistant.components")
    sys.modules["homeassistant.components"] = comp

    fe = types.ModuleType("homeassistant.components.frontend")
    fe.async_register_built_in_panel = MagicMock()
    fe.async_remove_panel = MagicMock()
    comp.frontend = fe
    sys.modules["homeassistant.components.frontend"] = fe

    ws = types.ModuleType("homeassistant.components.websocket_api")
    ws.websocket_command = lambda _s: (lambda fn: fn)
    ws.async_response = lambda fn: fn
    ws.async_register_command = MagicMock()
    ws.ActiveConnection = Any
    comp.websocket_api = ws
    sys.modules["homeassistant.components.websocket_api"] = ws

    http = types.ModuleType("homeassistant.components.http")
    http.HomeAssistantView = type("HomeAssistantView", (), {})
    http.StaticPathConfig = MagicMock
    sys.modules["homeassistant.components.http"] = http

    dt = types.ModuleType("homeassistant.components.device_tracker")
    dt.SourceType = type("SourceType", (), {"GPS": "gps"})
    sys.modules["homeassistant.components.device_tracker"] = dt

    dt_ce = types.ModuleType("homeassistant.components.device_tracker.config_entry")
    dt_ce.TrackerEntity = type("TrackerEntity", (), {})
    sys.modules["homeassistant.components.device_tracker.config_entry"] = dt_ce

    from dataclasses import dataclass

    @dataclass(frozen=True)
    class _SensorEntityDescription:
        key: str = ""
        name: str | None = None
        icon: str | None = None
        device_class: Any = None
        native_unit_of_measurement: Any = None
        state_class: Any = None

    @dataclass(frozen=True)
    class _BinarySensorEntityDescription:
        key: str = ""
        name: str | None = None
        icon: str | None = None
        device_class: Any = None

    sensor = types.ModuleType("homeassistant.components.sensor")
    sensor.SensorDeviceClass = type("SensorDeviceClass", (), {"BATTERY": "battery"})
    sensor.SensorStateClass = type("SensorStateClass", (), {"MEASUREMENT": "measurement", "TOTAL_INCREASING": "total_increasing"})
    sensor.SensorEntity = type("SensorEntity", (), {})
    sensor.SensorEntityDescription = _SensorEntityDescription
    sys.modules["homeassistant.components.sensor"] = sensor

    bs = types.ModuleType("homeassistant.components.binary_sensor")
    bs.BinarySensorDeviceClass = type("BinarySensorDeviceClass", (), {"MOVING": "moving", "PROBLEM": "problem", "BATTERY": "battery"})
    bs.BinarySensorEntity = type("BinarySensorEntity", (), {})
    bs.BinarySensorEntityDescription = _BinarySensorEntityDescription
    sys.modules["homeassistant.components.binary_sensor"] = bs

    btn = types.ModuleType("homeassistant.components.button")
    btn.ButtonEntity = type("ButtonEntity", (), {})
    sys.modules["homeassistant.components.button"] = btn

    sw = types.ModuleType("homeassistant.components.switch")
    sw.SwitchEntity = type("SwitchEntity", (), {"async_write_ha_state": lambda self: None})
    sys.modules["homeassistant.components.switch"] = sw


_install_ha_stubs()

from homeassistant.core import HomeAssistant
from custom_components.domolink_localiser.const import CAT_ITEM, CAT_PERSON, PLATFORMS
from custom_components.domolink_localiser.models import TrackedEntity
from custom_components.domolink_localiser.providers.airtag_webhook import AirTagWebhookProvider
from custom_components.domolink_localiser.tracking_engine import SmartTrackingEngine, haversine_m


def test_smart_tracking_engine_approaching_left_behind_privacy() -> None:
    hass = HomeAssistant()
    engine = SmartTrackingEngine(hass)

    owner = TrackedEntity(
        uid="p_jf",
        entry_id="e1",
        native_id="person.jf",
        name="Jean-Frédéric",
        category=CAT_PERSON,
        ecosystem="apple",
        source="ha_bridge",
        latitude=48.985,
        longitude=2.31,
        accuracy=15.0,
        battery_pct=12,
    )
    keys = TrackedEntity(
        uid="item_keys",
        entry_id="e1",
        native_id="airtag_keys",
        name="Clés voiture",
        category=CAT_ITEM,
        ecosystem="airtag",
        source="airtag_webhook",
        owner_uid="p_jf",
        latitude=48.995,  # ~1.1 km away from owner -> left behind!
        longitude=2.31,
        accuracy=15.0,
        left_behind_enabled=True,
    )

    async def _run() -> None:
        opts = {"enable_geocoding": False, "enable_osrm_eta": False}
        enriched, next_poll = await engine.enrich_entities([owner, keys], opts)
        p = next(e for e in enriched if e.uid == "p_jf")
        k = next(e for e in enriched if e.uid == "item_keys")
        assert p.distance_home_km is not None and p.distance_home_km > 1.0
        assert p.low_battery_away is True
        assert k.left_behind_alert is True
        assert next_poll > 0

        # Privacy mode masks coordinates in to_dict()
        engine.set_privacy("p_jf", 120)
        enriched2, _ = await engine.enrich_entities([owner, keys], opts)
        p2 = next(e for e in enriched2 if e.uid == "p_jf")
        d = p2.to_dict()
        assert d["is_private"] is True
        assert d["latitude"] is None
        assert d["address"] == "Mode Privé actif"

    asyncio.run(_run())


def test_airtag_webhook_provider() -> None:
    hass = HomeAssistant()
    prov = AirTagWebhookProvider(hass, "e_air", {})
    prov.upsert_item(
        {
            "serial": "AT-001",
            "name": "Sac à dos",
            "emoji": "🎒",
            "latitude": 48.8566,
            "longitude": 2.3522,
            "battery_pct": 100,
        }
    )
    items = asyncio.run(prov.async_fetch_entities())
    assert len(items) == 1
    assert items[0].name == "Sac à dos"
    assert items[0].ecosystem == "airtag"
    assert items[0].latitude == 48.8566


def test_all_platforms_importable() -> None:
    import importlib

    for platform in PLATFORMS:
        mod = importlib.import_module(f"custom_components.domolink_localiser.{platform}")
        assert hasattr(mod, "async_setup_entry")
