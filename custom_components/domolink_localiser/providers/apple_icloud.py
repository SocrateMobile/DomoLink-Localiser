"""Apple iCloud Find My provider using pyicloud (SRP-6a + 2FA + Play Sound + Lost Mode + existing HA account import)."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
import shutil
from typing import Any

from homeassistant.core import HomeAssistant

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


def discover_existing_ha_apple_accounts(hass: HomeAssistant) -> list[dict[str, str]]:
    """Detect Apple iCloud accounts already configured in HA (icloud / icloud3) without logging secrets."""
    found: list[dict[str, str]] = []
    seen_users: set[str] = set()

    # 1. Official HA 'icloud' config entries
    try:
        for entry in hass.config_entries.async_entries("icloud"):
            u = str(entry.data.get("username") or "").strip()
            p = str(entry.data.get("password") or "")
            if u and u.lower() not in seen_users:
                seen_users.add(u.lower())
                cookie_dir = ""
                if hasattr(hass, "config") and hasattr(hass.config, "path"):
                    cdir = Path(hass.config.path(".storage", "icloud"))
                    if cdir.is_dir():
                        cookie_dir = str(cdir)
                found.append(
                    {
                        "source": "icloud",
                        "label": f"{u} (iCloud HA)",
                        "apple_id": u,
                        "password": p,
                        "cookie_dir": cookie_dir,
                    }
                )
    except Exception:
        pass

    # 2. iCloud3 config entries & storage file (.storage/icloud3/configuration)
    try:
        for entry in hass.config_entries.async_entries("icloud3"):
            u = str(entry.data.get("username") or entry.data.get("apple_id") or "").strip()
            p = str(entry.data.get("password") or "")
            if u and u.lower() not in seen_users:
                seen_users.add(u.lower())
                found.append(
                    {
                        "source": "icloud3",
                        "label": f"{u} (iCloud3)",
                        "apple_id": u,
                        "password": p,
                        "cookie_dir": "",
                    }
                )
    except Exception:
        pass

    try:
        if hasattr(hass, "config") and hasattr(hass.config, "path"):
            ic3_cfg = Path(hass.config.path(".storage", "icloud3", "configuration"))
            if ic3_cfg.is_file():
                raw = json.loads(ic3_cfg.read_text(encoding="utf-8"))
                data = raw.get("data", raw) if isinstance(raw, dict) else {}
                acct_list = data.get("apple_accounts") or []
                if isinstance(acct_list, list):
                    for acct in acct_list:
                        if not isinstance(acct, dict):
                            continue
                        u = str(acct.get("username") or "").strip()
                        p = str(acct.get("password") or "")
                        if u and u.lower() not in seen_users:
                            seen_users.add(u.lower())
                            cdir = Path(hass.config.path(".storage", "icloud3", "cookies"))
                            found.append(
                                {
                                    "source": "icloud3",
                                    "label": f"{u} (iCloud3)",
                                    "apple_id": u,
                                    "password": p,
                                    "cookie_dir": str(cdir) if cdir.is_dir() else "",
                                }
                            )
                # Legacy single-account iCloud3 format
                tracking = data.get("tracking") or {}
                u_leg = str(tracking.get("username") or "").strip()
                p_leg = str(tracking.get("password") or "")
                if u_leg and u_leg.lower() not in seen_users:
                    seen_users.add(u_leg.lower())
                    found.append(
                        {
                            "source": "icloud3",
                            "label": f"{u_leg} (iCloud3)",
                            "apple_id": u_leg,
                            "password": p_leg,
                            "cookie_dir": "",
                        }
                    )
    except Exception:
        pass

    return found


class AppleICloudProvider(BaseLocationProvider):
    """Connects to Apple iCloud Find My via pyicloud (SRP-6a + 2FA + persistent cookies)."""

    source_key = SOURCE_APPLE_ICLOUD

    def __init__(self, hass: HomeAssistant, entry_id: str, config: dict[str, Any]) -> None:
        super().__init__(hass, entry_id, config)
        self._api: Any = None
        self._cookie_dir: str = str(config.get("cookie_dir") or "")
        if not self._cookie_dir and hasattr(hass, "config") and hasattr(hass.config, "path"):
            cdir = Path(hass.config.path(".storage", "domolink_localiser_icloud"))
            try:
                cdir.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
            self._cookie_dir = str(cdir)

    def _seed_existing_cookies_sync(self, apple_id: str) -> None:
        """Copy the newest existing HA iCloud / iCloud3 cookie & session files if available."""
        if not self._cookie_dir or not hasattr(self.hass, "config") or not hasattr(self.hass.config, "path"):
            return
        clean = re.sub(r"[^a-zA-Z0-9]+", "", apple_id.lower())
        if not clean:
            return
        dest_dir = Path(self._cookie_dir)
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            return
        dest_cookie = dest_dir / f"{clean}.cookiejar"
        dest_session = dest_dir / f"{clean}.session"
        dest_mtime = dest_session.stat().st_mtime if dest_session.is_file() else 0.0

        candidates = [
            (
                Path(self.hass.config.path(".storage", "icloud", f"{clean}.cookiejar")),
                Path(self.hass.config.path(".storage", "icloud", f"{clean}.session")),
            ),
            (
                Path(self.hass.config.path(".storage", "icloud3.apple_acct", f"{clean}.cookies")),
                Path(self.hass.config.path(".storage", "icloud3.apple_acct", f"{clean}.session")),
            ),
        ]
        best: tuple[float, Path, Path] | None = None
        for c_path, s_path in candidates:
            if c_path.is_file() and s_path.is_file():
                mtime = max(c_path.stat().st_mtime, s_path.stat().st_mtime)
                if mtime > dest_mtime and (best is None or mtime > best[0]):
                    best = (mtime, c_path, s_path)

        if best is not None:
            _, src_cookie, src_session = best
            try:
                shutil.copy2(src_cookie, dest_cookie)
                shutil.copy2(src_session, dest_session)
                _LOGGER.info(
                    "DomoLink Localiser: reused existing HA iCloud session from %s",
                    src_cookie.parent.name,
                )
            except Exception as err:
                _LOGGER.debug("DomoLink Localiser cookie seed skipped: %s", err)

    def export_session(self) -> dict[str, Any]:
        return {"cookie_dir": self._cookie_dir}

    def _create_api_sync(self, apple_id: str, password: str) -> Any:
        try:
            import pyicloud  # noqa: PLC0415
            from pyicloud import PyiCloudService  # noqa: PLC0415
            from pyicloud.exceptions import (  # noqa: PLC0415
                PyiCloudAPIResponseException,
                PyiCloudFailedLoginException,
            )
        except ImportError as err:
            raise ProviderConnectionError(
                "La bibliothèque pyicloud n'est pas encore installée — redémarrez Home Assistant après mise à jour."
            ) from err

        self._seed_existing_cookies_sync(apple_id)
        _LOGGER.debug(
            "DomoLink Localiser: initializing PyiCloudService (pyicloud=%s, cookie_dir=%s)",
            getattr(pyicloud, "__version__", "?"),
            self._cookie_dir,
        )
        try:
            api = PyiCloudService(
                apple_id,
                password,
                cookie_directory=self._cookie_dir or None,
            )
            return api
        except PyiCloudFailedLoginException as err:
            _LOGGER.warning("DomoLink Localiser Apple login rejected: %s", err)
            raise ProviderAuthError("Identifiant ou mot de passe Apple refusé.") from err
        except PyiCloudAPIResponseException as err:
            _LOGGER.warning("DomoLink Localiser Apple API error: %s", err)
            raise ProviderConnectionError(f"Erreur API Apple : {err}") from err
        except Exception as err:
            _LOGGER.warning("DomoLink Localiser Apple connection error: %s", err)
            raise ProviderConnectionError(f"Erreur connexion Apple : {err}") from err

    def _validate_2fa_sync(self, code: str) -> bool:
        if self._api is None:
            raise ProviderAuthError("Session Apple expirée, recommencez la connexion.")
        clean = re.sub(r"\D+", "", str(code)).strip()
        if len(clean) != 6:
            _LOGGER.warning("DomoLink Localiser Apple 2FA: code length is %d (expected 6)", len(clean))
            return False

        # Handle both modern 2FA (trusted device) and legacy 2SA
        if getattr(self._api, "requires_2fa", False):
            ok = False
            try:
                ok = bool(self._api.validate_2fa_code(clean))
            except Exception as err:
                _LOGGER.warning("DomoLink Localiser validate_2fa_code exception: %s", err)
                ok = False

            # Fallback for older pyicloud versions that reject Apple's HTTP 409/204 response format
            if not ok and hasattr(self._api, "session") and hasattr(self._api, "_get_auth_headers"):
                auth_ep = getattr(self._api, "AUTH_ENDPOINT", "https://idmsa.apple.com/appleauth/auth")
                headers = self._api._get_auth_headers(
                    {"Accept": "application/json", "Content-Type": "application/json"}
                )
                try:
                    raw_sess = getattr(self._api.session, "_session", self._api.session)
                    resp = raw_sess.post(
                        f"{auth_ep}/verify/trusteddevice/securitycode",
                        params=getattr(self._api, "params", None),
                        data=json.dumps({"securityCode": {"code": clean}}),
                        headers=headers,
                        timeout=15,
                    )
                    status = getattr(resp, "status_code", 0)
                    body_snippet = ""
                    try:
                        body_json = resp.json()
                        errs = body_json.get("serviceErrors") or body_json.get("error") or ""
                        body_snippet = str(errs)[:240]
                    except Exception:
                        body_snippet = str(getattr(resp, "text", ""))[:180]
                    _LOGGER.warning(
                        "DomoLink Localiser Apple 2FA direct check: HTTP %s (%s)",
                        status,
                        body_snippet or "no body",
                    )
                    if status in (200, 204):
                        ok = True
                    elif status == 409 and "-21669" not in body_snippet:
                        # Some Apple 2026 challenges return 409 even when trust_session can proceed
                        try:
                            if self._api.trust_session():
                                ok = True
                        except Exception:
                            pass
                except Exception as err:
                    _LOGGER.debug("DomoLink Localiser 2FA direct fallback error: %s", err)

            if ok:
                try:
                    if not getattr(self._api, "is_trusted_session", True):
                        self._api.trust_session()
                except Exception as err:
                    _LOGGER.debug("DomoLink Localiser trust_session warning: %s", err)
                try:
                    self._api.authenticate(force_refresh=True)
                except Exception:
                    pass
                return True

            _LOGGER.warning(
                "DomoLink Localiser Apple 2FA rejected (requires_2fa=%s, is_trusted=%s).",
                getattr(self._api, "requires_2fa", None),
                getattr(self._api, "is_trusted_session", None),
            )
            return False

        if getattr(self._api, "requires_2sa", False):
            devices = getattr(self._api, "trusted_devices", []) or []
            if devices:
                try:
                    return bool(self._api.validate_verification_code(devices[0], clean))
                except Exception as err:
                    _LOGGER.warning("DomoLink Localiser validate_verification_code exception: %s", err)
                    return False

        return True

    def _trigger_2fa_prompt_sync(self) -> None:
        """Trigger legacy 2SA code delivery if required (modern 2FA popup is already sent by SRP-6a)."""
        if self._api is None:
            return
        if getattr(self._api, "requires_2sa", False):
            devices = getattr(self._api, "trusted_devices", []) or []
            if devices:
                try:
                    self._api.send_verification_code(devices[0])
                except Exception:
                    pass

    async def async_authenticate(self, twofa_code: str | None = None) -> dict[str, Any]:
        """Authenticate with Apple ID via pyicloud SRP-6a + optional 2FA code."""
        apple_id = str(self.config.get(CONF_APPLE_ID) or "").strip()
        password = str(self.config.get(CONF_APPLE_PASSWORD) or "")
        if not apple_id or not password:
            raise ProviderAuthError("Identifiant Apple et mot de passe requis.")

        if twofa_code and self._api is not None:
            ok = await self.hass.async_add_executor_job(self._validate_2fa_sync, twofa_code)
            if not ok:
                raise ProviderAuthError("Code de vérification Apple 2FA invalide.")
            return self.export_session()

        self._api = await self.hass.async_add_executor_job(
            self._create_api_sync, apple_id, password
        )
        if getattr(self._api, "requires_2fa", False) or getattr(self._api, "requires_2sa", False):
            await self.hass.async_add_executor_job(self._trigger_2fa_prompt_sync)
            raise ProviderTwoFactorRequired(
                "Validation Apple 2FA requise : cliquez sur Autoriser sur votre appareil Apple puis saisissez le code à 6 chiffres."
            )
        return self.export_session()

    def _fetch_devices_sync(self) -> list[dict[str, Any]]:
        if self._api is None:
            apple_id = str(self.config.get(CONF_APPLE_ID) or "").strip()
            password = str(self.config.get(CONF_APPLE_PASSWORD) or "")
            self._api = self._create_api_sync(apple_id, password)
            if getattr(self._api, "requires_2fa", False):
                raise ProviderTwoFactorRequired("Session Apple 2FA expirée — réauthentification requise.")
        out: list[dict[str, Any]] = []
        for dev in self._api.devices:
            try:
                data = dev.data if isinstance(getattr(dev, "data", None), dict) else {}
                out.append(data)
            except Exception:
                continue
        return out

    async def async_fetch_entities(self) -> list[TrackedEntity]:
        devices = await self.hass.async_add_executor_job(self._fetch_devices_sync)
        results: list[TrackedEntity] = []
        for raw in devices:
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

    def _play_sound_sync(self, native_id: str, message: str) -> None:
        if self._api is None:
            raise ProviderAuthError("Session Apple iCloud non connectée.")
        dev = self._api.devices[native_id]
        dev.play_sound(subject=message or "Alerte DomoLink Localiser")

    async def async_play_sound(self, native_id: str, message: str = "DomoLink Localiser") -> None:
        try:
            await self.hass.async_add_executor_job(self._play_sound_sync, native_id, message)
        except Exception as err:
            raise ProviderConnectionError(f"Apple Play Sound échoué : {err}") from err

    def _lost_mode_sync(self, native_id: str, phone: str, message: str) -> None:
        if self._api is None:
            raise ProviderAuthError("Session Apple iCloud non connectée.")
        dev = self._api.devices[native_id]
        dev.lost_device(number=phone, text=message)

    async def async_lost_mode(
        self,
        native_id: str,
        enabled: bool,
        phone_number: str = "",
        message: str = "Cet appareil a été perdu. Merci de contacter son propriétaire.",
    ) -> None:
        try:
            await self.hass.async_add_executor_job(
                self._lost_mode_sync, native_id, phone_number, message
            )
        except Exception as err:
            raise ProviderConnectionError(f"Apple Mode Perdu échoué : {err}") from err
