#!/usr/bin/env python3
"""DomoLink Localiser — Compagnon macOS pour synchroniser vos AirTags vers Home Assistant.

Lit le cache local déchiffré par l'application Apple Localiser sur macOS
(`~/Library/Caches/com.apple.findmy.fmipcore/Items.data`) et pousse les positions GPS
de vos AirTags / objets Find My vers le webhook sécurisé de DomoLink Localiser.

Usage :
  export HA_URL="http://homeassistant.local:8123"
  export DOMOLINK_AIRTAG_TOKEN="votre_jeton_webhook"
  python3 domolink_airtag_sync.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import urllib.request

ITEMS_PATH = Path.home() / "Library" / "Caches" / "com.apple.findmy.fmipcore" / "Items.data"


def load_airtags() -> list[dict]:
    if not ITEMS_PATH.is_file():
        raise FileNotFoundError(
            f"Fichier introuvable : {ITEMS_PATH}\n"
            "Ouvrez l'app Localiser sur votre Mac et accordez l'Accès complet au disque à Terminal/Python."
        )
    raw = json.loads(ITEMS_PATH.read_text(encoding="utf-8"))
    items = []
    for entry in raw if isinstance(raw, list) else []:
        loc = entry.get("location") or {}
        if loc.get("latitude") is None or loc.get("longitude") is None:
            continue
        bat_status = entry.get("batteryStatus")
        bat_pct = 100 if bat_status == 1 else (30 if bat_status == 2 else (10 if bat_status == 3 else None))
        items.append(
            {
                "serial": entry.get("serialNumber") or entry.get("identifier"),
                "name": entry.get("name") or "AirTag",
                "emoji": (entry.get("role") or {}).get("emoji") or "🏷️",
                "latitude": loc.get("latitude"),
                "longitude": loc.get("longitude"),
                "accuracy": loc.get("horizontalAccuracy") or 20,
                "timestamp": loc.get("timeStamp"),
                "battery_pct": bat_pct,
                "address": (entry.get("address") or {}).get("formattedAddressLines", [None])[0],
            }
        )
    return items


def push_to_ha(ha_url: str, token: str, items: list[dict]) -> None:
    url = f"{ha_url.rstrip('/')}/api/domolink_localiser/airtags"
    body = json.dumps({"items": items}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-DomoLink-Token": token,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        print(f"Sync OK ({resp.status}): {len(items)} AirTag(s) envoyés vers {url}")


if __name__ == "__main__":
    ha_url = os.environ.get("HA_URL", "").strip()
    token = os.environ.get("DOMOLINK_AIRTAG_TOKEN", "").strip()
    if not ha_url or not token:
        print("Définissez HA_URL et DOMOLINK_AIRTAG_TOKEN avant de lancer ce script.", file=sys.stderr)
        sys.exit(1)
    airtags = load_airtags()
    push_to_ha(ha_url, token, airtags)
