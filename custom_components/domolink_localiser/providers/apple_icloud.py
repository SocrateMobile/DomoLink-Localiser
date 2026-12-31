"""Native async Apple iCloud Find My provider (login + 2FA + Play Sound + Lost Mode)."""
from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
from typing import Any

import aiohttp
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..const import (
    CAT_DEVICE,
    CONF_APPLE_ID,
    CONF_APPLE_PASSWORD,
    SOURCE_APPLE_ICLOUD,
)
from ..models import TrackedEntity
from . import (
    BaseLocationProvider,
    ProviderAuthError,
    ProviderConnectionError,
    ProviderTwoFactorRequired,
)

_LOGGER = logging.getLogger(__name__)

APPLE_AUTH_URL = "https://idmsa.apple.com/appleauth/auth/signin"
APPLE_2FA_URL = "https://idmsa.apple.com/appleauth/auth/verify/trusteddevice/securitycode"
APPLE_TRUST_URL = "https://idmsa.apple.com/appleauth/auth/2sv/trust"
ICLOUD_ACCOUNT_LOGIN_URL = "https://setup.icloud.com/setup/ws/1/accountLogin"
APPLE_WIDGET_KEY = "d39ba9916b7251055b22c7f910e2ea796ee65e98b2ddecea8f5dde8d9d1a815d"


def _apple_icon(device_class: str, model: str) -> str:
    txt = f"{device_class} {model}".lower()
    if "watch" in txt:
        return "mdi:watch"
    if "ipad" in txt:
        return "mdi:tablet"
    if "mac" in txt:
        return "mdi:laptop"
    if "airpods" in txt or "audio" in txt:
        return "mdi:headphones"
    return "mdi:cellphone"


class AppleICloudProvider(BaseLocationProvider):
    """Connects directly to Apple iCloud Find My (no external iCloud3 dependency)."""

    source_key = SOURCE_APPLE_ICLOUD

    def __init__(self, hass, entry_id: str, config: dict[str, Any]) -> None:
        super().__init__(hass, entry_id, config)
        self._ds_web_auth_token: str | None = config.get("ds_web_auth_token")
        self._trust_token: str | None = config.get("trust_token")
        self._scnt: str | None = config.get("scnt")
        self._session_id: str | None = config.get("session_id")
        self._findme_url: str | None = config.get("findme_url")
        self._cookies: dict[str, str] = dict(config.get("cookies") or {})

    def export_session(self) -> dict[str, Any]:
        return {
            "ds_web_auth_token": self._ds_web_auth_token,
            "trust_token": self._trust_token,
            "scnt": self._scnt,
            "session_id": self._session_id,
            "findme_url": self._findme_url,
            "cookies": dict(self._cookies),
        }

    def _auth_headers(self) -> dict[str, str]:
        h = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Apple-Widget-Key": APPLE_WIDGET_KEY,
            "X-Requested-With": "XMLHttpRequest",
            "Origin": "https://idmsa.apple.com",
            "Referer": "https://idmsa.apple.com/",
        }
        if self._scnt:
            h["scnt"] = self._scnt
        if self._session_id:
            h["X-Apple-ID-Session-Id"] = self._session_id
        return h

    def _icloud_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Origin": "https://www.icloud.com",
            "Referer": "https://www.icloud.com/",
        }

    async def async_authenticate(self, twofa_code: str | None = None) -> dict[str, Any]:
        """Authenticate with Apple ID + optional 6-digit 2FA code."""
        apple_id = str(self.config.get(CONF_APPLE_ID) or "").strip()
        password = str(self.config.get(CONF_APPLE_PASSWORD) or "")
        if not apple_id or not password:
            raise ProviderAuthError("Identifiant Apple et mot de passe requis.")

        session = async_get_clientsession(self.hass)
        timeout = aiohttp.ClientTimeout(total=20)

        try:
            if twofa_code and self._session_id and self._scnt:
                code_clean = re.sub(r"\D+", "", str(twofa_code))
                async with session.post(
                    APPLE_2FA_URL,
                    headers=self._auth_headers(),
                    json={"securityCode": {"code": code_clean}},
                    timeout=timeout,
                ) as resp:
                    if resp.status not in (200, 204):
                        raise ProviderAuthError(f"Code 2FA Apple refusé (HTTP {resp.status}).")
                async with session.get(
                    APPLE_TRUST_URL,
                    headers=self._auth_headers(),
                    timeout=timeout,
                ) as resp_t:
                    if resp_t.headers.get("X-Apple-Session-Token"):
                        self._ds_web_auth_token = resp_t.headers["X-Apple-Session-Token"]
                    if resp_t.headers.get("X-Apple-TwoSV-Trust-Token"):
                        self._trust_token = resp_t.headers["X-Apple-TwoSV-Trust-Token"]
            else:
                payload = {
                    "accountName": apple_id,
                    "password": password,
                    "rememberMe": True,
                    "trustTokens": [self._trust_token] if self._trust_token else [],
                }
                async with session.post(
                    APPLE_AUTH_URL,
                    headers=self._auth_headers(),
                    json=payload,
                    timeout=timeout,
                ) as resp:
                    if resp.headers.get("scnt"):
                        self._scnt = resp.headers["scnt"]
                    if resp.headers.get("X-Apple-ID-Session-Id"):
                        self._session_id = resp.headers["X-Apple-ID-Session-Id"]
                    if resp.headers.get("X-Apple-Session-Token"):
                        self._ds_web_auth_token = resp.headers["X-Apple-Session-Token"]
                    if resp.status == 409:
                        raise ProviderTwoFactorRequired(
                            "Validation Apple 2FA requise (saisissez le code à 6 chiffres reçu sur votre appareil Apple)."
                        )
                    if resp.status in (401, 403):
                        raise ProviderAuthError("Identifiants Apple refusés.")
                    if resp.status >= 400:
                        raise ProviderConnectionError(f"Erreur connexion Apple (HTTP {resp.status}).")

            # Exchange auth token for iCloud Find My webservice URL + cookies
            login_payload = {
                "dsWebAuthToken": self._ds_web_auth_token or "",
                "trustToken": self._trust_token or "",
                "extended_login": True,
            }
            async with session.post(
                ICLOUD_ACCOUNT_LOGIN_URL,
                headers=self._icloud_headers(),
                json=login_payload,
                timeout=timeout,
            ) as resp_l:
                if resp_l.status in (401, 403):
                    raise ProviderAuthError("Session iCloud refusée (reconnexion requise).")
                if resp_l.status >= 400:
                    raise ProviderConnectionError(f"Erreur iCloud accountLogin (HTTP {resp_l.status}).")
                data = await resp_l.json(content_type=None)
                for k, c in resp_l.cookies.items():
                    self._cookies[k] = c.value
                findme = (data.get("webservices") or {}).get("findme") or {}
                self._findme_url = findme.get("url")
                if not self._findme_url:
                    raise ProviderConnectionError("Service Apple Localiser (findme) indisponible sur ce compte.")
                return self.export_session()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ProviderConnectionError(f"Erreur réseau Apple iCloud : {err}") from err

    async def async_fetch_entities(self) -> list[TrackedEntity]:
        if not self._findme_url or not self._cookies:
            await self.async_authenticate()

        session = async_get_clientsession(self.hass)
        url = f"{self._findme_url.rstrip('/')}/fmipservice/client/web/refreshClient"
        body = {
            "clientContext": {
                "appName": "iCloud Find (Web)",
                "appVersion": "2.0",
                "shouldLocate": True,
                "selectedDevice": "all",
            }
        }
        try:
            async with session.post(
                url,
                headers=self._icloud_headers(),
                cookies=self._cookies,
                json=body,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status in (401, 450, 403):
                    raise ProviderAuthError(f"Session Apple iCloud expirée (HTTP {resp.status}).")
                if resp.status >= 400:
                    raise ProviderConnectionError(f"Erreur Apple Find My (HTTP {resp.status}).")
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ProviderConnectionError(f"Erreur réseau Apple Find My : {err}") from err

        devices = data.get("content") or []
        results: list[TrackedEntity] = []
        for raw in devices:
            if not isinstance(raw, dict):
                continue
            dev_id = str(raw.get("id") or "")
            if not dev_id:
                continue
            loc = raw.get("location") or {}
            lat = loc.get("latitude")
            lon = loc.get("longitude")
            acc = loc.get("horizontalAccuracy")
            ts_ms = loc.get("timeStamp")
            ts_s = float(ts_ms) / 1000.0 if ts_ms else None
            iso = (
                datetime.fromtimestamp(ts_s, tz=timezone.utc).isoformat()
                if ts_s
                else None
            )
            bat_raw = raw.get("batteryLevel")
            bat_pct = int(round(float(bat_raw) * 100)) if bat_raw is not None else None
            bat_status = str(raw.get("batteryStatus") or "").lower()
            charging = bat_status in ("charging", "charged")
            model = str(raw.get("modelDisplayName") or raw.get("deviceDisplayName") or raw.get("deviceClass") or "Apple")
            name = str(raw.get("name") or model)

            results.append(
                TrackedEntity(
                    uid=f"{self.entry_id}_apple_{re.sub(r'[^a-zA-Z0-9]+', '_', dev_id)[:24]}",
                    entry_id=self.entry_id,
                    native_id=dev_id,
                    name=name,
                    category=CAT_DEVICE,
                    ecosystem="apple",
                    source=SOURCE_APPLE_ICLOUD,
                    device_model=model,
                    icon=_apple_icon(str(raw.get("deviceClass") or ""), model),
                    latitude=float(lat) if lat is not None else None,
                    longitude=float(lon) if lon is not None else None,
                    accuracy=float(acc) if acc is not None else None,
                    last_seen_ts=ts_s,
                    last_seen_iso=iso,
                    online=str(raw.get("deviceStatus") or "") == "200",
                    battery_pct=bat_pct,
                    battery_charging=charging,
                    supports_play_sound=True,
                    supports_lost_mode=bool(raw.get("lostModeCapable", True)),
                    lost_mode_active=bool(raw.get("lostModeEnabled", False)),
                    fused_sources=["apple_icloud"],
                    extra={"device_class": raw.get("deviceClass"), "raw_model": raw.get("rawDeviceModel")},
                )
            )
        return results

    async def async_play_sound(self, native_id: str, message: str = "DomoLink Localiser") -> None:
        if not self._findme_url:
            raise ProviderAuthError("Session Apple iCloud non connectée.")
        session = async_get_clientsession(self.hass)
        url = f"{self._findme_url.rstrip('/')}/fmipservice/client/web/playSound"
        async with session.post(
            url,
            headers=self._icloud_headers(),
            cookies=self._cookies,
            json={"device": native_id, "subject": message or "Alerte DomoLink Localiser"},
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status >= 400:
                raise ProviderConnectionError(f"Apple Play Sound refusé (HTTP {resp.status}).")

    async def async_lost_mode(
        self,
        native_id: str,
        enabled: bool,
        phone_number: str = "",
        message: str = "Cet appareil a été perdu. Merci de contacter son propriétaire.",
    ) -> None:
        if not self._findme_url:
            raise ProviderAuthError("Session Apple iCloud non connectée.")
        session = async_get_clientsession(self.hass)
        url = f"{self._findme_url.rstrip('/')}/fmipservice/client/web/lostDevice"
        payload = {
            "device": native_id,
            "lostModeEnabled": bool(enabled),
            "trackingEnabled": bool(enabled),
            "ownerNbr": phone_number,
            "text": message,
            "emailUpdates": True,
        }
        async with session.post(
            url,
            headers=self._icloud_headers(),
            cookies=self._cookies,
            json=payload,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status >= 400:
                raise ProviderConnectionError(f"Apple Mode Perdu refusé (HTTP {resp.status}).")
