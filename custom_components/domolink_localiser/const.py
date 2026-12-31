"""Constants for DomoLink Localiser (Apple Find My + Google Find Hub + Smart Tracking)."""
from __future__ import annotations

DOMAIN = "domolink_localiser"
NAME = "DomoLink Localiser"
VERSION = "1.0.0"

PANEL_URL_PATH = "domolink-localiser"
PANEL_TITLE = "DomoLink Localiser"
PANEL_ICON = "mdi:map-marker-radius"
PANEL_MODULE_URL = f"/{DOMAIN}_panel/domolink-localiser-panel.js?v={VERSION}"

# Account / source types
SOURCE_HA_BRIDGE = "ha_bridge"
SOURCE_APPLE_ICLOUD = "apple_icloud"
SOURCE_GOOGLE_FIND = "google_find"
SOURCE_AIRTAG_WEBHOOK = "airtag_webhook"

SOURCE_LABELS = {
    SOURCE_HA_BRIDGE: "Pont Home Assistant (Personnes / Appareils / BLE / iCloud3)",
    SOURCE_APPLE_ICLOUD: "Apple Localiser (iCloud + 2FA)",
    SOURCE_GOOGLE_FIND: "Google Localiser / Find Hub (Android & Trackers)",
    SOURCE_AIRTAG_WEBHOOK: "AirTags & Objets Find My (Webhook macOS / BLE)",
}

# Item categories (Apple Find My 4 tabs)
CAT_PERSON = "person"
CAT_DEVICE = "device"
CAT_ITEM = "item"

# Config keys
CONF_SOURCE_TYPE = "source_type"
CONF_APPLE_ID = "apple_id"
CONF_APPLE_PASSWORD = "apple_password"
CONF_APPLE_2FA_CODE = "twofa_code"
CONF_GOOGLE_EMAIL = "google_email"
CONF_GOOGLE_AAS_TOKEN = "google_aas_token"
CONF_WEBHOOK_TOKEN = "webhook_token"
CONF_INCLUDE_PERSONS = "include_persons"
CONF_INCLUDE_TRACKERS = "include_trackers"
CONF_WIFI_TRACKER_MAP = "wifi_tracker_map"
CONF_SHOW_SIDEBAR = "show_sidebar"
CONF_APPROACHING_KM = "approaching_km"
CONF_APPROACHING_MIN = "approaching_min"
CONF_LEFT_BEHIND_M = "left_behind_m"
CONF_LOW_BATTERY_PCT = "low_battery_pct"
CONF_NOTIFY_SERVICE = "notify_service"
CONF_ENABLE_GEOCODING = "enable_geocoding"
CONF_ENABLE_OSRM_ETA = "enable_osrm_eta"

DEFAULT_SHOW_SIDEBAR = True
DEFAULT_APPROACHING_KM = 2.0
DEFAULT_APPROACHING_MIN = 5
DEFAULT_LEFT_BEHIND_M = 300
DEFAULT_LOW_BATTERY_PCT = 15
DEFAULT_ENABLE_GEOCODING = True
DEFAULT_ENABLE_OSRM_ETA = True

# Adaptive polling intervals (seconds)
POLL_HOME_S = 900       # 15 min when everyone is home / stationary
POLL_NORMAL_S = 180     # 3 min when away
POLL_APPROACHING_S = 45 # 45 s when approaching home (< approaching_km)

# GPS filtering & history
MAX_ACCURACY_M = 200.0
MAX_PLAUSIBLE_SPEED_KMH = 260.0
DRIVE_SPEED_THRESHOLD_KMH = 15.0
HISTORY_RETENTION_S = 7 * 86400
HISTORY_MIN_DIST_M = 35.0
HISTORY_MIN_INTERVAL_S = 60

# Services & Events
SERVICE_PLAY_SOUND = "play_sound"
SERVICE_LOST_MODE = "lost_mode"
SERVICE_FORCE_LOCATE = "force_locate"
SERVICE_SET_PRIVACY = "set_privacy_mode"
SERVICE_CHECKIN_SOS = "send_checkin_sos"
SERVICE_PUSH_ITEM = "push_item_location"

EVENT_APPROACHING = f"{DOMAIN}_approaching"
EVENT_LEFT_BEHIND = f"{DOMAIN}_left_behind"
EVENT_ZONE_CHANGE = f"{DOMAIN}_zone_change"
EVENT_LOW_BATTERY = f"{DOMAIN}_low_battery"
EVENT_CHECKIN_SOS = f"{DOMAIN}_checkin_sos"

STORAGE_KEY_STATE = f"{DOMAIN}_persisted_state"
STORAGE_VERSION = 1

PLATFORMS = ("device_tracker", "sensor", "binary_sensor", "button", "switch")
