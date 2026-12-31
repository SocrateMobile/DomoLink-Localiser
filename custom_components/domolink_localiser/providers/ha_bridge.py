"""Home Assistant Bridge Provider: unifies person.*, device_tracker.*, iCloud3, Companion App, Wi-Fi Box & BLE."""
from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any

from ..const import (
    CAT_DEVICE,
    CAT_ITEM,
    CAT_PERSON,
    CONF_INCLUDE_PERSONS,
    CONF_INCLUDE_TRACKERS,
    DOMAIN,
    SOURCE_HA_BRIDGE,
)
from ..models import TrackedEntity
from . import BaseLocationProvider, ProviderConnectionError

_ITEM_HINTS = ("airtag", "tag", "tile", "smarttag", "chipolo", "pebblebee", "ble", "beacon", "cle", "clé", "keys", "wallet", "portefeuille", "sac", "bag", "velo", "vélo", "bike", "car", "voiture")
_APPLE_HINTS = ("iphone", "ipad", "macbook", "imac", "watch", "airpods", "icloud", "apple", "airtag")
_GOOGLE_HINTS = ("pixel", "android", "samsung", "galaxy", "oneplus", "xiaomi", "wear", "google", "chipolo", "pebblebee", "mototag")


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


class HABridgeProvider(BaseLocationProvider):
    """Discovers persons, mobile devices, iCloud3 entities & BLE trackers already in Home Assistant."""

    source_key = SOURCE_HA_BRIDGE

    def _find_matching_battery(self, name_hint: str, entity_id: str) -> tuple[int | None, bool | None]:
        """Find a matching sensor.*_battery_level or *_battery in hass.states."""
        base = entity_id.split(".", 1)[-1].lower()
        name_slug = _slug(name_hint)
        candidates = (
            f"sensor.{base}_battery_level",
            f"sensor.{base}_battery",
            f"sensor.{name_slug}_battery_level",
            f"sensor.{name_slug}_battery",
        )
        for cid in candidates:
            st = self.hass.states.get(cid)
            if st is not None and st.state not in ("unknown", "unavailable", "none", ""):
                try:
                    return int(round(float(st.state))), None
                except (TypeError, ValueError):
                    pass
        return None, None

    def _find_wifi_home_match(self, base_slug: str) -> bool:
        """Check if a local router/Wi-Fi tracker confirms this device is on LAN (home)."""
        for st in self.hass.states.async_all("device_tracker"):
            if st.entity_id.startswith(f"device_tracker.{DOMAIN}_"):
                continue
            attrs = st.attributes or {}
            src_type = str(attrs.get("source_type") or "").lower()
            if src_type not in ("router", "bluetooth", "bluetooth_le"):
                continue
            if st.state == "home" and base_slug and base_slug in st.entity_id.lower():
                return True
        return False

    async def async_fetch_entities(self) -> list[TrackedEntity]:
        include_persons = bool(self.config.get(CONF_INCLUDE_PERSONS, True))
        include_trackers = bool(self.config.get(CONF_INCLUDE_TRACKERS, True))
        results: list[TrackedEntity] = []
        seen_eids: set[str] = set()

        # 1. Persons (person.*)
        if include_persons:
            for st in self.hass.states.async_all("person"):
                attrs = st.attributes or {}
                name = str(attrs.get("friendly_name") or st.entity_id.split(".", 1)[-1])
                lat = attrs.get("latitude")
                lon = attrs.get("longitude")
                acc = attrs.get("gps_accuracy")
                src_eid = str(attrs.get("source") or "")
                bat: int | None = None
                charging: bool | None = None
                if src_eid:
                    src_st = self.hass.states.get(src_eid)
                    if src_st and src_st.attributes:
                        raw_b = src_st.attributes.get("battery_level") or src_st.attributes.get("battery")
                        if raw_b is not None:
                            try:
                                bat = int(round(float(raw_b)))
                            except (TypeError, ValueError):
                                pass
                if bat is None:
                    bat, charging = self._find_matching_battery(name, src_eid or st.entity_id)

                fused = ["ha_person"]
                if st.state == "home":
                    fused.append("wifi_home")
                elif self._find_wifi_home_match(_slug(name)):
                    fused.append("wifi_home")

                eco = "ha"
                hint = f"{src_eid} {name}".lower()
                if any(h in hint for h in _APPLE_HINTS):
                    eco = "apple"
                elif any(h in hint for h in _GOOGLE_HINTS):
                    eco = "google"

                seen_eids.add(st.entity_id)
                if src_eid:
                    seen_eids.add(src_eid)

                results.append(
                    TrackedEntity(
                        uid=f"{self.entry_id}_person_{_slug(st.entity_id)}",
                        entry_id=self.entry_id,
                        native_id=st.entity_id,
                        name=name,
                        category=CAT_PERSON,
                        ecosystem=eco,
                        source=SOURCE_HA_BRIDGE,
                        device_model=str(attrs.get("source") or "Personne HA"),
                        avatar_url=attrs.get("entity_picture"),
                        icon="mdi:account-circle",
                        latitude=float(lat) if lat is not None else None,
                        longitude=float(lon) if lon is not None else None,
                        accuracy=float(acc) if acc is not None else None,
                        zone=st.state if st.state not in ("unknown", "unavailable") else "unknown",
                        last_seen_iso=st.last_updated.isoformat() if getattr(st, "last_updated", None) else datetime.now(tz=timezone.utc).isoformat(),
                        online=st.state != "unavailable",
                        battery_pct=bat,
                        battery_charging=charging,
                        supports_play_sound=bool(src_eid and "mobile_app" in src_eid),
                        fused_sources=fused,
                        ha_entity_id=st.entity_id,
                    )
                )

        # 2. Device trackers (GPS, iCloud3, Companion App, BLE/AirTags)
        if include_trackers:
            for st in self.hass.states.async_all("device_tracker"):
                if st.entity_id in seen_eids or st.entity_id.startswith(f"device_tracker.{DOMAIN}_"):
                    continue
                attrs = st.attributes or {}
                src_type = str(attrs.get("source_type") or "").lower()
                lat = attrs.get("latitude")
                lon = attrs.get("longitude")
                name = str(attrs.get("friendly_name") or st.entity_id.split(".", 1)[-1])
                hint = f"{st.entity_id} {name} {attrs.get('device_type') or ''}".lower()

                is_item = any(h in hint for h in _ITEM_HINTS) or src_type in ("bluetooth_le",)
                # Skip plain router MAC trackers that have no GPS and aren't BLE items
                if lat is None and lon is None and not is_item:
                    continue

                eco = "ha"
                if "airtag" in hint:
                    eco = "airtag"
                elif any(h in hint for h in _APPLE_HINTS):
                    eco = "apple"
                elif any(h in hint for h in _GOOGLE_HINTS):
                    eco = "google"
                elif src_type in ("bluetooth", "bluetooth_le"):
                    eco = "ble"

                raw_b = attrs.get("battery_level") or attrs.get("battery")
                bat = None
                if raw_b is not None:
                    try:
                        bat = int(round(float(raw_b)))
                    except (TypeError, ValueError):
                        pass
                if bat is None:
                    bat, _ = self._find_matching_battery(name, st.entity_id)

                fused = [f"ha_{src_type or 'gps'}"]
                if st.state == "home" and src_type in ("bluetooth", "bluetooth_le", "router"):
                    fused.append("ble_home" if "bluetooth" in src_type else "wifi_home")

                results.append(
                    TrackedEntity(
                        uid=f"{self.entry_id}_trk_{_slug(st.entity_id)}",
                        entry_id=self.entry_id,
                        native_id=st.entity_id,
                        name=name,
                        category=CAT_ITEM if is_item else CAT_DEVICE,
                        ecosystem=eco,
                        source=SOURCE_HA_BRIDGE,
                        device_model=str(attrs.get("device_type") or attrs.get("model") or src_type.upper() or "Tracker"),
                        avatar_url=attrs.get("entity_picture"),
                        icon="mdi:tag-outline" if is_item else ("mdi:laptop" if "mac" in hint else "mdi:cellphone"),
                        latitude=float(lat) if lat is not None else None,
                        longitude=float(lon) if lon is not None else None,
                        accuracy=float(attrs["gps_accuracy"]) if attrs.get("gps_accuracy") is not None else None,
                        zone=st.state if st.state not in ("unknown", "unavailable") else "unknown",
                        last_seen_iso=st.last_updated.isoformat() if getattr(st, "last_updated", None) else datetime.now(tz=timezone.utc).isoformat(),
                        online=st.state != "unavailable",
                        battery_pct=bat,
                        supports_play_sound="mobile_app" in st.entity_id.lower() or "iphone" in hint or "ipad" in hint,
                        fused_sources=fused,
                        ha_entity_id=st.entity_id,
                    )
                )

        return results

    async def async_play_sound(self, native_id: str, message: str = "DomoLink Localiser") -> None:
        """Ring a Companion App device via critical notification sound."""
        slug = native_id.split(".", 1)[-1]
        svc = f"mobile_app_{slug}"
        if self.hass.services.has_service("notify", svc):
            await self.hass.services.async_call(
                "notify",
                svc,
                {
                    "title": "🔔 DomoLink Localiser",
                    "message": message or "Localisation de votre appareil",
                    "data": {
                        "push": {"sound": {"name": "default", "critical": 1, "volume": 1.0}},
                        "ttl": 0,
                        "priority": "high",
                        "channel": "alarm_stream",
                    },
                },
                blocking=True,
            )
            return
        raise ProviderConnectionError(
            f"Service notify.{svc} introuvable pour faire sonner {native_id}."
        )
