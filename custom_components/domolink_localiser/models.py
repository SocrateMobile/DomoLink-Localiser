"""Normalized data models for DomoLink Localiser."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class TrackPoint:
    """Single historical GPS point."""

    ts: float
    lat: float
    lon: float
    accuracy: float = 0.0
    speed_kmh: float = 0.0
    zone: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TrackedEntity:
    """Unified representation of a Person, Device (Apple/Android) or Item (AirTag/Tracker)."""

    uid: str
    entry_id: str
    native_id: str
    name: str
    category: str  # "person" | "device" | "item"
    ecosystem: str  # "apple" | "google" | "ha" | "airtag" | "ble"
    source: str  # provider key
    device_model: str = ""
    owner_uid: str | None = None
    avatar_url: str | None = None
    icon: str = "mdi:cellphone"

    # Location
    latitude: float | None = None
    longitude: float | None = None
    accuracy: float | None = None
    altitude: float | None = None
    zone: str = "unknown"  # "home" | zone name | "not_home" | "unknown"
    address: str | None = None
    last_seen_iso: str | None = None
    last_seen_ts: float | None = None
    online: bool = True

    # Telemetry & Smart Tracking (iCloud3-grade)
    battery_pct: int | None = None
    battery_charging: bool | None = None
    distance_home_km: float | None = None
    eta_home_min: int | None = None
    direction: str = "stationary"  # "home" | "towards" | "away" | "stationary"
    speed_kmh: float = 0.0
    is_driving: bool = False
    daily_distance_km: float = 0.0
    approaching_home: bool = False

    # Parking memory (auto-saved when driving stops)
    parked_lat: float | None = None
    parked_lon: float | None = None
    parked_address: str | None = None
    parked_at_iso: str | None = None

    # Capabilities & Alerts
    supports_play_sound: bool = False
    supports_lost_mode: bool = False
    lost_mode_active: bool = False
    left_behind_enabled: bool = False
    left_behind_alert: bool = False
    low_battery_away: bool = False
    privacy_until_ts: float | None = None

    # Multi-source fusion metadata
    fused_sources: list[str] = field(default_factory=list)
    ha_entity_id: str | None = None
    history: list[TrackPoint] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_private(self) -> bool:
        import time
        return bool(self.privacy_until_ts and self.privacy_until_ts > time.time())

    def to_dict(self, include_history: bool = True) -> dict[str, Any]:
        d = asdict(self)
        d["is_private"] = self.is_private
        if self.is_private:
            # Mask exact coordinates in UI when Ghost / Privacy Mode is active
            d["latitude"] = None
            d["longitude"] = None
            d["address"] = "Mode Privé actif"
            d["history"] = []
        elif not include_history:
            d["history"] = []
        return d
