"""Google Find Hub (Localiser mon appareil) provider — Android, Wear OS & Find Hub Trackers."""
from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
from typing import Any

import aiohttp
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..const import (
    CAT_DEVICE,
    CAT_ITEM,
    CONF_GOOGLE_AAS_TOKEN,
    CONF_GOOGLE_EMAIL,
    SOURCE_GOOGLE_FIND,
)
from ..models import TrackedEntity
from . import BaseLocationProvider, ProviderAuthError, ProviderConnectionError

_LOGGER = logging.getLogger(__name__)

GOOGLE_FIND_LIST_URL = "https://android.googleapis.com/nova/nbe_list_devices"
GOOGLE_FIND_ACTION_URL = "https://android.googleapis.com/nova/nbe_execute_action"


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


class GoogleFindHubProvider(BaseLocationProvider):
    """Connects to Google Find Hub (via HA googlefindmy bridge or Google Nova API token)."""

    source_key = SOURCE_GOOGLE_FIND

    async def async_fetch_entities(self) -> list[TrackedEntity]:
        results: list[TrackedEntity] = []
        seen: set[str] = set()

        # 1. Native bridge with googlefindmy / google_find_my if installed on HA
        for st in self.hass.states.async_all("device_tracker"):
            attrs = st.attributes or {}
            eid_low = st.entity_id.lower()
            src = str(attrs.get("integration") or attrs.get("source") or "").lower()
            if not (
                "googlefindmy" in eid_low
                or "find_my" in eid_low
                or "googlefindmy" in src
                or attrs.get("google_device_id")
            ):
                continue
            lat = attrs.get("latitude")
            lon = attrs.get("longitude")
            name = str(attrs.get("friendly_name") or st.entity_id.split(".", 1)[-1])
            dev_type = str(attrs.get("device_type") or attrs.get("model") or "Android").lower()
            is_tracker = any(k in dev_type or k in name.lower() for k in ("tag", "chipolo", "pebblebee", "tracker", "beacon", "keys", "wallet"))
            raw_bat = attrs.get("battery_level") or attrs.get("battery")
            bat = int(round(float(raw_bat))) if raw_bat is not None else None
            seen.add(st.entity_id)
            results.append(
                TrackedEntity(
                    uid=f"{self.entry_id}_gfind_{_slug(st.entity_id)}",
                    entry_id=self.entry_id,
                    native_id=str(attrs.get("google_device_id") or st.entity_id),
                    name=name,
                    category=CAT_ITEM if is_tracker else CAT_DEVICE,
                    ecosystem="google",
                    source=SOURCE_GOOGLE_FIND,
                    device_model=str(attrs.get("model") or ("Google Find Tracker" if is_tracker else "Android")),
                    icon="mdi:tag-outline" if is_tracker else "mdi:cellphone-android",
                    latitude=float(lat) if lat is not None else None,
                    longitude=float(lon) if lon is not None else None,
                    accuracy=float(attrs["gps_accuracy"]) if attrs.get("gps_accuracy") is not None else None,
                    zone=st.state if st.state not in ("unknown", "unavailable") else "unknown",
                    last_seen_iso=st.last_updated.isoformat() if getattr(st, "last_updated", None) else datetime.now(tz=timezone.utc).isoformat(),
                    online=st.state != "unavailable",
                    battery_pct=bat,
                    supports_play_sound=True,
                    fused_sources=["google_find_hub"],
                    ha_entity_id=st.entity_id,
                )
            )

        # 2. Direct Google Find Hub REST call when an OAuth / AAS bearer token is provided
        token = str(self.config.get(CONF_GOOGLE_AAS_TOKEN) or "").strip()
        if token and not results:
            session = async_get_clientsession(self.hass)
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "User-Agent": "fmd/20006320; gzip",
            }
            try:
                async with session.post(
                    GOOGLE_FIND_LIST_URL,
                    headers=headers,
                    json={"account": self.config.get(CONF_GOOGLE_EMAIL) or ""},
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    if resp.status in (401, 403):
                        raise ProviderAuthError("Jeton Google Find Hub invalide ou expiré.")
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        for dev in (data.get("devices") or []):
                            if not isinstance(dev, dict):
                                continue
                            did = str(dev.get("id") or dev.get("canonicId") or "")
                            if not did or did in seen:
                                continue
                            loc = dev.get("location") or {}
                            lat = loc.get("latitude")
                            lon = loc.get("longitude")
                            name = str(dev.get("name") or dev.get("model") or did)
                            is_tag = bool(dev.get("isTracker")) or str(dev.get("type") or "").lower() in ("tracker", "beacon")
                            results.append(
                                TrackedEntity(
                                    uid=f"{self.entry_id}_gfind_{_slug(did)}",
                                    entry_id=self.entry_id,
                                    native_id=did,
                                    name=name,
                                    category=CAT_ITEM if is_tag else CAT_DEVICE,
                                    ecosystem="google",
                                    source=SOURCE_GOOGLE_FIND,
                                    device_model=str(dev.get("model") or "Google Find Hub"),
                                    icon="mdi:tag-outline" if is_tag else "mdi:cellphone-android",
                                    latitude=float(lat) if lat is not None else None,
                                    longitude=float(lon) if lon is not None else None,
                                    accuracy=float(loc["accuracy"]) if loc.get("accuracy") is not None else None,
                                    battery_pct=int(dev["battery"]) if dev.get("battery") is not None else None,
                                    online=True,
                                    supports_play_sound=True,
                                    fused_sources=["google_find_hub"],
                                )
                            )
            except ProviderAuthError:
                raise
            except (aiohttp.ClientError, TimeoutError) as err:
                _LOGGER.debug("Google Find Hub direct query failed: %s", err)

        return results

    async def async_play_sound(self, native_id: str, message: str = "DomoLink Localiser") -> None:
        # 1. Try googlefindmy HA button/service if present
        slug = _slug(native_id.split(".", 1)[-1])
        btn_eid = f"button.{slug}_play_sound"
        if self.hass.states.get(btn_eid) is not None:
            await self.hass.services.async_call(
                "button", "press", {"entity_id": btn_eid}, blocking=True
            )
            return
        if self.hass.services.has_service("googlefindmy", "play_sound"):
            await self.hass.services.async_call(
                "googlefindmy", "play_sound", {"device_id": native_id}, blocking=True
            )
            return
        token = str(self.config.get(CONF_GOOGLE_AAS_TOKEN) or "").strip()
        if token:
            session = async_get_clientsession(self.hass)
            async with session.post(
                GOOGLE_FIND_ACTION_URL,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                json={"deviceId": native_id, "action": "START_SOUND"},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status < 400:
                    return
        raise ProviderConnectionError(
            f"Impossible de faire sonner {native_id} sur Google Find Hub (vérifiez le jeton ou le pont googlefindmy)."
        )
