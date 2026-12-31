"""AirTags & Find My Items provider (fed by macOS companion webhook or HA service)."""
from __future__ import annotations

from datetime import datetime, timezone
import re
import time
from typing import Any

from ..const import CAT_ITEM, SOURCE_AIRTAG_WEBHOOK
from ..models import TrackedEntity
from . import BaseLocationProvider


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


class AirTagWebhookProvider(BaseLocationProvider):
    """Stores and serves real GPS positions of AirTags / Find My items pushed from macOS."""

    source_key = SOURCE_AIRTAG_WEBHOOK

    def __init__(self, hass, entry_id: str, config: dict[str, Any]) -> None:
        super().__init__(hass, entry_id, config)
        self._items: dict[str, dict[str, Any]] = {}

    def load_items(self, raw: dict[str, Any] | None) -> None:
        if isinstance(raw, dict):
            self._items = {str(k): dict(v) for k, v in raw.items() if isinstance(v, dict)}

    def export_items(self) -> dict[str, dict[str, Any]]:
        return dict(self._items)

    def upsert_item(self, payload: dict[str, Any]) -> str:
        """Register or update a single AirTag / Find My item GPS reading."""
        raw_id = str(
            payload.get("serial")
            or payload.get("identifier")
            or payload.get("id")
            or payload.get("name")
            or ""
        ).strip()
        if not raw_id:
            raise ValueError("Missing AirTag identifier or name")
        key = _slug(raw_id)
        now = time.time()
        ts = payload.get("timestamp")
        ts_f = float(ts) / 1000.0 if (ts and float(ts) > 1e12) else (float(ts) if ts else now)
        self._items[key] = {
            "id": raw_id,
            "name": str(payload.get("name") or raw_id),
            "latitude": float(payload["latitude"]) if payload.get("latitude") is not None else None,
            "longitude": float(payload["longitude"]) if payload.get("longitude") is not None else None,
            "accuracy": float(payload["accuracy"]) if payload.get("accuracy") is not None else 20.0,
            "battery_pct": int(payload["battery_pct"]) if payload.get("battery_pct") is not None else None,
            "icon": str(payload.get("icon") or "mdi:tag-outline"),
            "emoji": str(payload.get("emoji") or "🏷️"),
            "address": payload.get("address"),
            "last_seen_ts": ts_f,
            "last_seen_iso": datetime.fromtimestamp(ts_f, tz=timezone.utc).isoformat(),
        }
        return key

    async def async_fetch_entities(self) -> list[TrackedEntity]:
        results: list[TrackedEntity] = []
        for key, item in self._items.items():
            results.append(
                TrackedEntity(
                    uid=f"{self.entry_id}_airtag_{key}",
                    entry_id=self.entry_id,
                    native_id=str(item.get("id") or key),
                    name=str(item.get("name") or key),
                    category=CAT_ITEM,
                    ecosystem="airtag",
                    source=SOURCE_AIRTAG_WEBHOOK,
                    device_model="Apple AirTag / Find My Item",
                    icon=str(item.get("icon") or "mdi:tag-outline"),
                    latitude=item.get("latitude"),
                    longitude=item.get("longitude"),
                    accuracy=item.get("accuracy"),
                    address=item.get("address"),
                    last_seen_ts=item.get("last_seen_ts"),
                    last_seen_iso=item.get("last_seen_iso"),
                    online=True,
                    battery_pct=item.get("battery_pct"),
                    left_behind_enabled=True,
                    fused_sources=["apple_airtag_relay"],
                    extra={"emoji": item.get("emoji", "🏷️")},
                )
            )
        return results
