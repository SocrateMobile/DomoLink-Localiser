"""DomoLink Localiser — Unified Apple Localiser + Google Find Hub + Smart Tracking for Home Assistant."""
from __future__ import annotations

import hmac
import logging
from pathlib import Path
from typing import Any

from aiohttp import web
import voluptuous as vol

from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall

from .const import (
    CONF_NOTIFY_SERVICE,
    CONF_SHOW_SIDEBAR,
    CONF_WEBHOOK_TOKEN,
    DEFAULT_SHOW_SIDEBAR,
    DOMAIN,
    EVENT_CHECKIN_SOS,
    PANEL_ICON,
    PANEL_MODULE_URL,
    PANEL_TITLE,
    PANEL_URL_PATH,
    PLATFORMS,
    SERVICE_CHECKIN_SOS,
    SERVICE_FORCE_LOCATE,
    SERVICE_LOST_MODE,
    SERVICE_PLAY_SOUND,
    SERVICE_PUSH_ITEM,
    SERVICE_SET_PRIVACY,
)
from .coordinator import DomoLinkLocaliserCoordinator, async_get_shared_engine
from .providers.airtag_webhook import AirTagWebhookProvider

_LOGGER = logging.getLogger(__name__)


def _all_coordinators(hass: HomeAssistant) -> list[DomoLinkLocaliserCoordinator]:
    return list((hass.data.get(DOMAIN, {}).get("coordinators") or {}).values())


def _find_entity_and_coordinator(
    hass: HomeAssistant, uid: str
) -> tuple[DomoLinkLocaliserCoordinator | None, Any]:
    for coord in _all_coordinators(hass):
        if coord.data and uid in coord.data:
            return coord, coord.data[uid]
    return None, None


def _build_dashboard_payload(hass: HomeAssistant) -> dict[str, Any]:
    engine = hass.data.get(DOMAIN, {}).get("engine")
    zones = engine.get_zones() if engine else []
    items: list[dict[str, Any]] = []
    for coord in _all_coordinators(hass):
        for ent in (coord.data or {}).values():
            items.append(ent.to_dict(include_history=True))

    # Deduplicate / sort: Persons first, then Devices, then Items
    cat_order = {"person": 0, "device": 1, "item": 2}
    items.sort(key=lambda x: (cat_order.get(x["category"], 9), x["name"].lower()))

    home_zone = next((z for z in zones if z["is_home"]), None)
    return {
        "entities": items,
        "zones": zones,
        "home": home_zone,
        "counts": {
            "total": len(items),
            "persons": sum(1 for i in items if i["category"] == "person"),
            "devices": sum(1 for i in items if i["category"] == "device"),
            "items": sum(1 for i in items if i["category"] == "item"),
            "home": sum(1 for i in items if i["zone"] == "home"),
            "alerts": sum(1 for i in items if i["left_behind_alert"] or i["low_battery_away"] or i["lost_mode_active"]),
        },
    }


class AirTagWebhookView(HomeAssistantView):
    """Secure HTTP Webhook receiving real GPS positions of AirTags from companion macOS script."""

    url = "/api/domolink_localiser/airtags"
    name = "api:domolink_localiser:airtags"
    requires_auth = False  # Authenticated via constant-time X-DomoLink-Token header

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def post(self, request: web.Request) -> web.Response:
        token = (request.headers.get("X-DomoLink-Token") or "").strip()
        if not token:
            return web.json_response({"error": "Missing X-DomoLink-Token"}, status=401)

        target_coord: DomoLinkLocaliserCoordinator | None = None
        for coord in _all_coordinators(self.hass):
            if isinstance(coord.provider, AirTagWebhookProvider):
                expected = str(coord.entry.data.get(CONF_WEBHOOK_TOKEN) or "").strip()
                if expected and hmac.compare_digest(token, expected):
                    target_coord = coord
                    break

        if target_coord is None or not isinstance(target_coord.provider, AirTagWebhookProvider):
            return web.json_response({"error": "Invalid token"}, status=403)

        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "Invalid JSON"}, status=400)

        raw_items = body.get("items") if isinstance(body, dict) and isinstance(body.get("items"), list) else [body]
        updated = 0
        for item in raw_items:
            if isinstance(item, dict):
                try:
                    target_coord.provider.upsert_item(item)
                    updated += 1
                except ValueError:
                    continue

        await target_coord.async_save_airtags()
        await target_coord.async_request_refresh()
        return web.json_response({"ok": True, "updated": updated})


async def _async_register_panel(hass: HomeAssistant, show_sidebar: bool) -> None:
    domain_data = hass.data.setdefault(DOMAIN, {})
    frontend_dir = Path(__file__).parent / "frontend"
    if not domain_data.get("static_registered") and frontend_dir.is_dir():
        try:
            await hass.http.async_register_static_paths(
                [StaticPathConfig(f"/{DOMAIN}_panel", str(frontend_dir), cache_headers=False)]
            )
            domain_data["static_registered"] = True
        except Exception as err:
            _LOGGER.debug("Static path skipped: %s", err)

    if show_sidebar and not domain_data.get("panel_registered"):
        try:
            frontend.async_register_built_in_panel(
                hass,
                component_name="custom",
                sidebar_title=PANEL_TITLE,
                sidebar_icon=PANEL_ICON,
                frontend_url_path=PANEL_URL_PATH,
                config={
                    "_panel_custom": {
                        "name": "domolink-localiser-panel",
                        "embed_iframe": False,
                        "trust_external": False,
                        "module_url": PANEL_MODULE_URL,
                    }
                },
                require_admin=False,
            )
            domain_data["panel_registered"] = True
        except Exception as err:
            _LOGGER.debug("Sidebar panel skipped: %s", err)
    elif not show_sidebar and domain_data.get("panel_registered"):
        try:
            frontend.async_remove_panel(hass, PANEL_URL_PATH)
        except Exception:
            pass
        domain_data["panel_registered"] = False


async def async_set_sidebar_visible(
    hass: HomeAssistant, entry: ConfigEntry, visible: bool
) -> None:
    await _async_register_panel(hass, visible)
    new_opts = {**entry.options, CONF_SHOW_SIDEBAR: bool(visible)}
    if entry.options.get(CONF_SHOW_SIDEBAR) != bool(visible):
        hass.config_entries.async_update_entry(entry, options=new_opts)


def _register_ws_commands(hass: HomeAssistant) -> None:
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("ws_registered"):
        return

    @websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/dashboard"})
    @websocket_api.async_response
    async def ws_dashboard(hass: HomeAssistant, conn: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
        conn.send_result(msg["id"], _build_dashboard_payload(hass))

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"{DOMAIN}/action",
            vol.Required("action"): str,
            vol.Optional("uid"): str,
            vol.Optional("params"): dict,
        }
    )
    @websocket_api.async_response
    async def ws_action(hass: HomeAssistant, conn: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
        action = msg["action"]
        uid = msg.get("uid") or ""
        params = msg.get("params") or {}
        engine = hass.data.get(DOMAIN, {}).get("engine")

        try:
            if action == "force_locate":
                if uid:
                    coord, _ = _find_entity_and_coordinator(hass, uid)
                    if coord:
                        await coord.async_request_refresh()
                else:
                    for c in _all_coordinators(hass):
                        await c.async_request_refresh()
            elif action == "play_sound":
                coord, ent = _find_entity_and_coordinator(hass, uid)
                if not coord or not ent:
                    raise ValueError("Appareil introuvable")
                await coord.provider.async_play_sound(ent.native_id, str(params.get("message") or "DomoLink Localiser"))
            elif action == "lost_mode":
                coord, ent = _find_entity_and_coordinator(hass, uid)
                if not coord or not ent:
                    raise ValueError("Appareil introuvable")
                await coord.provider.async_lost_mode(
                    ent.native_id,
                    bool(params.get("enabled", True)),
                    str(params.get("phone_number") or ""),
                    str(params.get("message") or "Appareil perdu — merci de contacter son propriétaire."),
                )
                await coord.async_request_refresh()
            elif action == "set_privacy" and engine:
                engine.set_privacy(uid, int(params.get("duration_minutes", 120)))
                coord, _ = _find_entity_and_coordinator(hass, uid)
                if coord:
                    await coord.async_request_refresh()
            elif action == "set_left_behind" and engine:
                engine.set_left_behind(uid, bool(params.get("enabled", True)), params.get("owner_uid"))
                coord, _ = _find_entity_and_coordinator(hass, uid)
                if coord:
                    await coord.async_request_refresh()
            elif action == "checkin_sos":
                coord, ent = _find_entity_and_coordinator(hass, uid)
                is_sos = bool(params.get("sos", False))
                label = ent.name if ent else "Membre"
                lat = ent.latitude if ent else None
                lon = ent.longitude if ent else None
                addr = (ent.address if ent else None) or "Position inconnue"
                maps_link = f"https://maps.google.com/?q={lat},{lon}" if (lat is not None and lon is not None) else ""
                hass.bus.async_fire(
                    EVENT_CHECKIN_SOS,
                    {"uid": uid, "name": label, "sos": is_sos, "latitude": lat, "longitude": lon, "address": addr, "maps_url": maps_link},
                )
                # Send notification if configured on any entry
                for c in _all_coordinators(hass):
                    nsvc = str(c.entry.options.get(CONF_NOTIFY_SERVICE) or c.entry.data.get(CONF_NOTIFY_SERVICE) or "").strip()
                    if nsvc and "." in nsvc:
                        dom, svc = nsvc.split(".", 1)
                        await hass.services.async_call(
                            dom,
                            svc,
                            {
                                "title": f"{'🚨 SOS Familial' if is_sos else '✅ Check-in'} — {label}",
                                "message": f"{label} : {addr} {maps_link}".strip(),
                            },
                            blocking=False,
                        )
                        break
            else:
                raise ValueError(f"Action inconnue : {action}")

            conn.send_result(msg["id"], {"ok": True, "dashboard": _build_dashboard_payload(hass)})
        except Exception as err:
            conn.send_error(msg["id"], "action_failed", str(err))

    websocket_api.async_register_command(hass, ws_dashboard)
    websocket_api.async_register_command(hass, ws_action)
    domain_data["ws_registered"] = True


def _register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_FORCE_LOCATE):
        return

    async def _handle_force_locate(call: ServiceCall) -> None:
        uid = call.data.get("uid")
        if uid:
            coord, _ = _find_entity_and_coordinator(hass, uid)
            if coord:
                await coord.async_request_refresh()
        else:
            for c in _all_coordinators(hass):
                await c.async_request_refresh()

    async def _handle_play_sound(call: ServiceCall) -> None:
        coord, ent = _find_entity_and_coordinator(hass, call.data["uid"])
        if coord and ent:
            await coord.provider.async_play_sound(ent.native_id, str(call.data.get("message") or "DomoLink Localiser"))

    async def _handle_lost_mode(call: ServiceCall) -> None:
        coord, ent = _find_entity_and_coordinator(hass, call.data["uid"])
        if coord and ent:
            await coord.provider.async_lost_mode(
                ent.native_id,
                bool(call.data.get("enabled", True)),
                str(call.data.get("phone_number") or ""),
                str(call.data.get("message") or ""),
            )

    async def _handle_privacy(call: ServiceCall) -> None:
        engine = hass.data.get(DOMAIN, {}).get("engine")
        if engine:
            engine.set_privacy(call.data["uid"], int(call.data.get("duration_minutes", 120)))
            coord, _ = _find_entity_and_coordinator(hass, call.data["uid"])
            if coord:
                await coord.async_request_refresh()

    async def _handle_checkin_sos(call: ServiceCall) -> None:
        uid = call.data["uid"]
        _, ent = _find_entity_and_coordinator(hass, uid)
        hass.bus.async_fire(
            EVENT_CHECKIN_SOS,
            {
                "uid": uid,
                "name": ent.name if ent else uid,
                "sos": bool(call.data.get("sos", False)),
                "latitude": ent.latitude if ent else None,
                "longitude": ent.longitude if ent else None,
                "address": ent.address if ent else None,
            },
        )

    async def _handle_push_item(call: ServiceCall) -> None:
        for coord in _all_coordinators(hass):
            if isinstance(coord.provider, AirTagWebhookProvider):
                coord.provider.upsert_item(dict(call.data))
                await coord.async_save_airtags()
                await coord.async_request_refresh()
                return

    hass.services.async_register(DOMAIN, SERVICE_FORCE_LOCATE, _handle_force_locate, schema=vol.Schema({vol.Optional("uid"): str}))
    hass.services.async_register(DOMAIN, SERVICE_PLAY_SOUND, _handle_play_sound, schema=vol.Schema({vol.Required("uid"): str, vol.Optional("message"): str}))
    hass.services.async_register(DOMAIN, SERVICE_LOST_MODE, _handle_lost_mode, schema=vol.Schema({vol.Required("uid"): str, vol.Optional("enabled", default=True): bool, vol.Optional("phone_number"): str, vol.Optional("message"): str}))
    hass.services.async_register(DOMAIN, SERVICE_SET_PRIVACY, _handle_privacy, schema=vol.Schema({vol.Required("uid"): str, vol.Optional("duration_minutes", default=120): int}))
    hass.services.async_register(DOMAIN, SERVICE_CHECKIN_SOS, _handle_checkin_sos, schema=vol.Schema({vol.Required("uid"): str, vol.Optional("sos", default=False): bool}))
    hass.services.async_register(
        DOMAIN,
        SERVICE_PUSH_ITEM,
        _handle_push_item,
        schema=vol.Schema(
            {
                vol.Required("name"): str,
                vol.Optional("serial"): str,
                vol.Required("latitude"): vol.Coerce(float),
                vol.Required("longitude"): vol.Coerce(float),
                vol.Optional("accuracy", default=20.0): vol.Coerce(float),
                vol.Optional("battery_pct"): vol.Coerce(int),
                vol.Optional("emoji"): str,
                vol.Optional("address"): str,
            }
        ),
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a DomoLink Localiser source/account."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    coordinators: dict[str, DomoLinkLocaliserCoordinator] = domain_data.setdefault("coordinators", {})

    engine = await async_get_shared_engine(hass)
    coordinator = DomoLinkLocaliserCoordinator(hass, entry, engine)
    await coordinator.async_load_airtags()
    await coordinator.async_config_entry_first_refresh()
    coordinators[entry.entry_id] = coordinator

    if not domain_data.get("webhook_registered"):
        try:
            hass.http.register_view(AirTagWebhookView(hass))
            domain_data["webhook_registered"] = True
        except Exception:
            pass

    show_sidebar = bool(entry.options.get(CONF_SHOW_SIDEBAR, entry.data.get(CONF_SHOW_SIDEBAR, DEFAULT_SHOW_SIDEBAR)))
    await _async_register_panel(hass, show_sidebar)
    _register_ws_commands(hass)
    _register_services(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        domain_data = hass.data.get(DOMAIN, {})
        coordinators = domain_data.get("coordinators", {})
        coordinators.pop(entry.entry_id, None)
        if not coordinators and domain_data.get("panel_registered"):
            try:
                frontend.async_remove_panel(hass, PANEL_URL_PATH)
            except Exception:
                pass
            domain_data["panel_registered"] = False
    return unload_ok
