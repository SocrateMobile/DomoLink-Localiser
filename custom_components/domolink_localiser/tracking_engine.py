"""Smart Tracking Engine: anti-jump GPS filter, multi-source fusion, ETA, driving/parking, alerts & history."""
from __future__ import annotations

from datetime import datetime, timezone
import logging
import math
import time
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CAT_ITEM,
    DEFAULT_APPROACHING_KM,
    DEFAULT_APPROACHING_MIN,
    DEFAULT_LEFT_BEHIND_M,
    DEFAULT_LOW_BATTERY_PCT,
    DRIVE_SPEED_THRESHOLD_KMH,
    EVENT_APPROACHING,
    EVENT_LEFT_BEHIND,
    EVENT_LOW_BATTERY,
    EVENT_ZONE_CHANGE,
    HISTORY_MIN_DIST_M,
    HISTORY_MIN_INTERVAL_S,
    HISTORY_RETENTION_S,
    MAX_ACCURACY_M,
    MAX_PLAUSIBLE_SPEED_KMH,
    POLL_APPROACHING_S,
    POLL_HOME_S,
    POLL_NORMAL_S,
)
from .models import TrackPoint, TrackedEntity

_LOGGER = logging.getLogger(__name__)


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters between two WGS84 coordinates."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


class SmartTrackingEngine:
    """Enriches raw entity positions with iCloud3/Life360-grade intelligence."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        # Persisted per-uid memory: last known good position, history, parking, privacy, left_behind, daily km
        self._memory: dict[str, dict[str, Any]] = {}
        self._geocode_cache: dict[tuple[int, int], tuple[float, str]] = {}
        self._eta_cache: dict[tuple[int, int], tuple[float, int]] = {}
        self._last_geocode_ts: float = 0.0
        self._dirty: bool = False

    def load_state(self, data: dict[str, Any] | None) -> None:
        if isinstance(data, dict):
            self._memory = {
                str(k): dict(v) for k, v in data.items() if isinstance(v, dict)
            }

    def export_state(self) -> dict[str, Any]:
        self._dirty = False
        return self._memory

    @property
    def dirty(self) -> bool:
        return self._dirty

    def set_privacy(self, uid: str, duration_minutes: int) -> float | None:
        mem = self._memory.setdefault(uid, {})
        if duration_minutes <= 0:
            mem.pop("privacy_until_ts", None)
            self._dirty = True
            return None
        until = time.time() + duration_minutes * 60
        mem["privacy_until_ts"] = until
        self._dirty = True
        return until

    def set_left_behind(self, uid: str, enabled: bool, owner_uid: str | None = None) -> None:
        mem = self._memory.setdefault(uid, {})
        mem["left_behind_enabled"] = bool(enabled)
        if owner_uid is not None:
            mem["owner_uid"] = owner_uid
        self._dirty = True

    def get_zones(self) -> list[dict[str, Any]]:
        """Read all Home Assistant zone.* entities (including zone.home)."""
        zones: list[dict[str, Any]] = []
        try:
            for st in self.hass.states.async_all("zone"):
                attrs = st.attributes or {}
                lat = attrs.get("latitude")
                lon = attrs.get("longitude")
                if lat is None or lon is None:
                    continue
                zones.append(
                    {
                        "entity_id": st.entity_id,
                        "name": str(attrs.get("friendly_name") or st.entity_id.split(".", 1)[-1]),
                        "slug": st.entity_id.split(".", 1)[-1].lower(),
                        "latitude": float(lat),
                        "longitude": float(lon),
                        "radius": float(attrs.get("radius") or 100.0),
                        "icon": str(attrs.get("icon") or "mdi:map-marker"),
                        "is_home": st.entity_id == "zone.home",
                    }
                )
        except Exception:
            pass
        if not any(z["is_home"] for z in zones):
            cfg = getattr(self.hass, "config", None)
            if cfg and getattr(cfg, "latitude", None) is not None and getattr(cfg, "longitude", None) is not None:
                zones.insert(
                    0,
                    {
                        "entity_id": "zone.home",
                        "name": getattr(cfg, "location_name", None) or "Domicile",
                        "slug": "home",
                        "latitude": float(cfg.latitude),
                        "longitude": float(cfg.longitude),
                        "radius": 100.0,
                        "icon": "mdi:home",
                        "is_home": True,
                    },
                )
        return zones

    def _resolve_zone(
        self, lat: float, lon: float, zones: list[dict[str, Any]]
    ) -> tuple[str, float | None]:
        """Return (zone_name_or_home_or_not_home, distance_home_m)."""
        dist_home_m: float | None = None
        matched_zone: str | None = None
        best_dist = float("inf")

        for z in zones:
            d = haversine_m(lat, lon, z["latitude"], z["longitude"])
            if z["is_home"]:
                dist_home_m = d
            if d <= z["radius"] and d < best_dist:
                best_dist = d
                matched_zone = "home" if z["is_home"] else z["name"]

        return (matched_zone or "not_home"), dist_home_m

    async def _reverse_geocode(self, lat: float, lon: float) -> str | None:
        """Polite cached reverse geocoding via OpenStreetMap Nominatim (max 1 req/1.5s)."""
        key = (round(lat * 2000), round(lon * 2000))  # ~50m grid cache
        now = time.time()
        cached = self._geocode_cache.get(key)
        if cached and (now - cached[0]) < 3600:
            return cached[1]
        if (now - self._last_geocode_ts) < 1.5:
            return cached[1] if cached else None

        self._last_geocode_ts = now
        try:
            session = async_get_clientsession(self.hass)
            url = (
                f"https://nominatim.openstreetmap.org/reverse"
                f"?format=jsonv2&lat={lat:.6f}&lon={lon:.6f}&zoom=17&addressdetails=1"
            )
            headers = {"User-Agent": "DomoLink-Localiser/1.0 (Home Assistant)"}
            async with session.get(
                url, headers=headers, timeout=aiohttp.ClientTimeout(total=6)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    addr = data.get("address") or {}
                    road = addr.get("road") or addr.get("pedestrian") or addr.get("suburb") or ""
                    num = addr.get("house_number") or ""
                    city = addr.get("city") or addr.get("town") or addr.get("village") or addr.get("municipality") or ""
                    label = " ".join(p for p in (num, road) if p).strip()
                    if city:
                        label = f"{label}, {city}" if label else city
                    if not label:
                        label = str(data.get("display_name") or "").split(",")[0]
                    if label:
                        self._geocode_cache[key] = (now, label)
                        return label
        except Exception:
            pass
        return cached[1] if cached else None

    async def _compute_osrm_eta_min(
        self, lat: float, lon: float, home_lat: float, home_lon: float, dist_km: float
    ) -> int:
        """Estimate driving ETA to home in minutes via public OSRM with Haversine fallback."""
        if dist_km < 0.15:
            return 0
        key = (round(lat * 500), round(lon * 500))  # ~200m grid cache
        now = time.time()
        cached = self._eta_cache.get(key)
        if cached and (now - cached[0]) < 300:
            return cached[1]
        try:
            session = async_get_clientsession(self.hass)
            url = (
                f"https://router.project-osrm.org/route/v1/driving/"
                f"{lon:.5f},{lat:.5f};{home_lon:.5f},{home_lat:.5f}?overview=false"
            )
            async with session.get(
                url, timeout=aiohttp.ClientTimeout(total=5)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json(content_type=None)
                    routes = data.get("routes") or []
                    if routes and routes[0].get("duration") is not None:
                        eta = max(1, int(round(float(routes[0]["duration"]) / 60.0)))
                        self._eta_cache[key] = (now, eta)
                        return eta
        except Exception:
            pass
        # Clean Haversine fallback (~45 km/h average urban/suburban)
        return max(1, int(round((dist_km / 45.0) * 60.0)))

    async def _notify_if_configured(
        self, notify_service: str, title: str, message: str
    ) -> None:
        if not notify_service or "." not in notify_service:
            return
        dom, svc = notify_service.split(".", 1)
        try:
            await self.hass.services.async_call(
                dom, svc, {"title": title, "message": message}, blocking=False
            )
        except Exception:
            pass

    async def enrich_entities(
        self,
        entities: list[TrackedEntity],
        options: dict[str, Any],
    ) -> tuple[list[TrackedEntity], int]:
        """Apply anti-jump filter, zone/Wi-Fi fusion, ETA, driving/parking, history & alerts.

        Returns (enriched_entities, recommended_next_poll_seconds).
        """
        now = time.time()
        today_str = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
        zones = self.get_zones()
        home_zone = next((z for z in zones if z["is_home"]), None)

        approaching_km = float(options.get("approaching_km", DEFAULT_APPROACHING_KM))
        approaching_min = int(options.get("approaching_min", DEFAULT_APPROACHING_MIN))
        left_behind_m = float(options.get("left_behind_m", DEFAULT_LEFT_BEHIND_M))
        low_bat_pct = int(options.get("low_battery_pct", DEFAULT_LOW_BATTERY_PCT))
        notify_svc = str(options.get("notify_service") or "").strip()
        do_geocode = bool(options.get("enable_geocoding", True))
        do_osrm = bool(options.get("enable_osrm_eta", True))

        any_away = False
        any_approaching = False

        for ent in entities:
            mem = self._memory.setdefault(ent.uid, {})
            ent.privacy_until_ts = mem.get("privacy_until_ts")
            if "left_behind_enabled" in mem:
                ent.left_behind_enabled = bool(mem["left_behind_enabled"])
            if mem.get("owner_uid"):
                ent.owner_uid = str(mem["owner_uid"])

            # Restore parking memory
            ent.parked_lat = mem.get("parked_lat")
            ent.parked_lon = mem.get("parked_lon")
            ent.parked_address = mem.get("parked_address")
            ent.parked_at_iso = mem.get("parked_at_iso")

            # Restore persisted Last Known Location if device is offline / missing GPS
            if ent.latitude is None or ent.longitude is None:
                if mem.get("last_lat") is not None and mem.get("last_lon") is not None:
                    ent.latitude = float(mem["last_lat"])
                    ent.longitude = float(mem["last_lon"])
                    ent.accuracy = mem.get("last_acc")
                    ent.address = mem.get("last_address")
                    ent.last_seen_iso = mem.get("last_seen_iso")
                    ent.last_seen_ts = mem.get("last_seen_ts")
            else:
                # Anti-jump GPS filter
                acc = float(ent.accuracy) if ent.accuracy is not None else 25.0
                prev_lat = mem.get("last_lat")
                prev_lon = mem.get("last_lon")
                prev_ts = mem.get("last_ts")
                rejected = False
                if acc > MAX_ACCURACY_M and prev_lat is not None and prev_lon is not None:
                    rejected = True
                elif prev_lat is not None and prev_lon is not None and prev_ts is not None:
                    dt = max(1.0, now - float(prev_ts))
                    step_m = haversine_m(float(prev_lat), float(prev_lon), ent.latitude, ent.longitude)
                    speed_kmh = (step_m / 1000.0) / (dt / 3600.0)
                    if step_m > 300.0 and speed_kmh > MAX_PLAUSIBLE_SPEED_KMH:
                        rejected = True
                    else:
                        ent.speed_kmh = round(speed_kmh if step_m >= 25.0 else 0.0, 1)
                        # Accumulate daily distance
                        if mem.get("daily_date") != today_str:
                            mem["daily_date"] = today_str
                            mem["daily_km"] = 0.0
                        if 25.0 <= step_m <= 250000.0:
                            mem["daily_km"] = round(float(mem.get("daily_km", 0.0)) + step_m / 1000.0, 2)
                            self._dirty = True

                if rejected:
                    ent.latitude = float(prev_lat)
                    ent.longitude = float(prev_lon)
                    ent.address = mem.get("last_address")
                else:
                    mem["last_lat"] = ent.latitude
                    mem["last_lon"] = ent.longitude
                    mem["last_acc"] = acc
                    mem["last_ts"] = now
                    ent.last_seen_ts = ent.last_seen_ts or now
                    ent.last_seen_iso = ent.last_seen_iso or datetime.fromtimestamp(
                        ent.last_seen_ts, tz=timezone.utc
                    ).isoformat()
                    mem["last_seen_ts"] = ent.last_seen_ts
                    mem["last_seen_iso"] = ent.last_seen_iso
                    self._dirty = True

            ent.daily_distance_km = float(mem.get("daily_km", 0.0))

            # Zone resolution + Home distance + ETA + Direction
            if ent.latitude is not None and ent.longitude is not None:
                # If Wi-Fi / BLE local fusion already confirmed "home", trust it!
                if "wifi_home" in ent.fused_sources or "ble_home" in ent.fused_sources:
                    ent.zone = "home"
                    ent.distance_home_km = 0.0
                    ent.eta_home_min = 0
                    ent.direction = "home"
                else:
                    z_name, dist_home_m = self._resolve_zone(ent.latitude, ent.longitude, zones)
                    ent.zone = z_name
                    if dist_home_m is not None:
                        ent.distance_home_km = round(dist_home_m / 1000.0, 2)
                        prev_dist_km = mem.get("last_dist_home_km")
                        if z_name == "home":
                            ent.direction = "home"
                            ent.eta_home_min = 0
                        else:
                            any_away = True
                            if prev_dist_km is not None:
                                diff = ent.distance_home_km - float(prev_dist_km)
                                if diff <= -0.08:
                                    ent.direction = "towards"
                                elif diff >= 0.08:
                                    ent.direction = "away"
                                else:
                                    ent.direction = "stationary"
                            else:
                                ent.direction = "stationary"
                            if do_osrm and home_zone:
                                ent.eta_home_min = await self._compute_osrm_eta_min(
                                    ent.latitude,
                                    ent.longitude,
                                    home_zone["latitude"],
                                    home_zone["longitude"],
                                    ent.distance_home_km,
                                )
                            else:
                                ent.eta_home_min = max(1, int(round((ent.distance_home_km / 45.0) * 60.0)))
                        mem["last_dist_home_km"] = ent.distance_home_km

                # Reverse geocoding (cached)
                if do_geocode and ent.zone != "home":
                    addr = await self._reverse_geocode(ent.latitude, ent.longitude)
                    if addr:
                        ent.address = addr
                        mem["last_address"] = addr
                elif ent.zone == "home" and home_zone:
                    ent.address = home_zone["name"]

                # Driving & Auto-Parking detection
                was_driving = bool(mem.get("was_driving", False))
                ent.is_driving = ent.speed_kmh >= DRIVE_SPEED_THRESHOLD_KMH and ent.zone != "home"
                if was_driving and not ent.is_driving and ent.zone != "home":
                    # Just stopped driving -> memorize parking spot!
                    ent.parked_lat = ent.latitude
                    ent.parked_lon = ent.longitude
                    ent.parked_address = ent.address
                    ent.parked_at_iso = datetime.now(tz=timezone.utc).isoformat()
                    mem["parked_lat"] = ent.parked_lat
                    mem["parked_lon"] = ent.parked_lon
                    mem["parked_address"] = ent.parked_address
                    mem["parked_at_iso"] = ent.parked_at_iso
                    self._dirty = True
                mem["was_driving"] = ent.is_driving

                # Predictive pre-arrival (approaching home)
                was_approaching = bool(mem.get("was_approaching", False))
                ent.approaching_home = (
                    ent.direction == "towards"
                    and ent.zone != "home"
                    and (
                        (ent.distance_home_km is not None and ent.distance_home_km <= approaching_km)
                        or (ent.eta_home_min is not None and ent.eta_home_min <= approaching_min)
                    )
                )
                if ent.approaching_home:
                    any_approaching = True
                    if not was_approaching:
                        self.hass.bus.async_fire(
                            EVENT_APPROACHING,
                            {
                                "uid": ent.uid,
                                "name": ent.name,
                                "distance_km": ent.distance_home_km,
                                "eta_min": ent.eta_home_min,
                            },
                        )
                        await self._notify_if_configured(
                            notify_svc,
                            f"🎯 {ent.name} arrive bientôt",
                            f"{ent.name} est à {ent.distance_home_km} km (~{ent.eta_home_min} min du domicile).",
                        )
                mem["was_approaching"] = ent.approaching_home

                # Zone entry / exit notification
                prev_zone = mem.get("last_zone")
                if prev_zone and prev_zone != ent.zone and ent.zone != "unknown":
                    self.hass.bus.async_fire(
                        EVENT_ZONE_CHANGE,
                        {
                            "uid": ent.uid,
                            "name": ent.name,
                            "from_zone": prev_zone,
                            "to_zone": ent.zone,
                        },
                    )
                mem["last_zone"] = ent.zone

                # Rolling 7-day history
                raw_hist: list[dict[str, Any]] = mem.setdefault("history", [])
                cutoff = now - HISTORY_RETENTION_S
                if raw_hist and raw_hist[0].get("ts", 0) < cutoff:
                    raw_hist[:] = [p for p in raw_hist if p.get("ts", 0) >= cutoff]
                    self._dirty = True
                should_add = not raw_hist
                if not should_add:
                    last_p = raw_hist[-1]
                    moved_m = haversine_m(last_p["lat"], last_p["lon"], ent.latitude, ent.longitude)
                    dt_h = now - float(last_p["ts"])
                    should_add = (moved_m >= HISTORY_MIN_DIST_M and dt_h >= HISTORY_MIN_INTERVAL_S) or dt_h >= 1800
                if should_add:
                    raw_hist.append(
                        {
                            "ts": round(now),
                            "lat": round(ent.latitude, 6),
                            "lon": round(ent.longitude, 6),
                            "accuracy": round(float(ent.accuracy or 0.0), 1),
                            "speed_kmh": ent.speed_kmh,
                            "zone": ent.zone,
                        }
                    )
                    if len(raw_hist) > 1500:
                        raw_hist[:] = raw_hist[-1500:]
                    self._dirty = True
                ent.history = [
                    TrackPoint(
                        ts=float(p["ts"]),
                        lat=float(p["lat"]),
                        lon=float(p["lon"]),
                        accuracy=float(p.get("accuracy", 0.0)),
                        speed_kmh=float(p.get("speed_kmh", 0.0)),
                        zone=str(p.get("zone", "")),
                    )
                    for p in raw_hist[-200:]
                ]

            # Low battery away alert
            was_low = bool(mem.get("was_low_bat_away", False))
            ent.low_battery_away = (
                ent.battery_pct is not None
                and ent.battery_pct <= low_bat_pct
                and not ent.battery_charging
                and ent.zone != "home"
            )
            if ent.low_battery_away and not was_low:
                self.hass.bus.async_fire(
                    EVENT_LOW_BATTERY,
                    {
                        "uid": ent.uid,
                        "name": ent.name,
                        "battery_pct": ent.battery_pct,
                        "address": ent.address,
                    },
                )
                await self._notify_if_configured(
                    notify_svc,
                    f"🔋 Batterie faible — {ent.name}",
                    f"{ent.name} est à {ent.battery_pct}% hors du domicile ({ent.address or 'position enregistrée'}).",
                )
            mem["was_low_bat_away"] = ent.low_battery_away

        # Left-behind alert check (items/devices with left_behind_enabled vs owner position)
        by_uid = {e.uid: e for e in entities}
        for ent in entities:
            if not ent.left_behind_enabled and ent.category != CAT_ITEM:
                continue
            if not ent.left_behind_enabled or ent.zone == "home":
                ent.left_behind_alert = False
                continue
            owner = by_uid.get(ent.owner_uid) if ent.owner_uid else None
            if (
                owner is not None
                and ent.latitude is not None
                and ent.longitude is not None
                and owner.latitude is not None
                and owner.longitude is not None
            ):
                sep_m = haversine_m(ent.latitude, ent.longitude, owner.latitude, owner.longitude)
                mem = self._memory.setdefault(ent.uid, {})
                was_lb = bool(mem.get("was_left_behind", False))
                ent.left_behind_alert = sep_m >= left_behind_m
                if ent.left_behind_alert and not was_lb:
                    self.hass.bus.async_fire(
                        EVENT_LEFT_BEHIND,
                        {
                            "uid": ent.uid,
                            "name": ent.name,
                            "owner": owner.name,
                            "distance_m": round(sep_m),
                            "address": ent.address,
                        },
                    )
                    await self._notify_if_configured(
                        notify_svc,
                        f"⚠️ Objet oublié — {ent.name}",
                        f"{ent.name} est resté à {round(sep_m)} m de {owner.name} ({ent.address or 'voir carte'}).",
                    )
                mem["was_left_behind"] = ent.left_behind_alert

        next_poll = (
            POLL_APPROACHING_S
            if any_approaching
            else (POLL_NORMAL_S if any_away else POLL_HOME_S)
        )
        return entities, next_poll
