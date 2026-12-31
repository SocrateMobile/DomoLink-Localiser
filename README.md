# 📡 DomoLink Localiser — Apple Localiser + Google Find Hub + Remplaçant iCloud3

Intégration Home Assistant unifiée qui réunit **Apple Localiser (iCloud + 2FA)**, **Google Localiser / Find Hub (Android & Trackers)**, vos **AirTags** (BLE local + compagnon macOS) et vos **entités Home Assistant** dans une interface **copie conforme d'Apple Localiser** avec un moteur de suivi intelligent de niveau iCloud3/Life360.

## ✨ Fonctionnalités complètes (`v1.0.0`)

- **Interface copie conforme Apple Localiser** (`DomoLink Localiser` dans la barre latérale, avec switch visible/caché instantané & thème **🌓 Auto / ☀️ Clair / 🌙 Sombre**) :
  - Carte plein écran (Plan Clair / Sombre / Satellite, avatars, cercles de précision, zones, tracés d'historique 24h/7j).
  - 4 onglets : **👥 Personnes**, **📱 Appareils**, **🏷️ Objets**, **📍 Zones**.
  - Fiche détaillée : **🔔 Faire sonner**, **🧭 Google Maps /  Plans**, **🔒 Mode Perdu**, **⚠️ Alerte d'oubli**, **🕵️ Mode Privé (2h)**, **🅿️ Stationnement mémorisé**, **✅ Check-in**, **🚨 SOS Familial**.
- **Moteur de suivi intelligent** :
  - Polling adaptatif (15 min à domicile, 3 min en déplacement, 45 s en approche `< 2 km`).
  - Filtre anti-saut GPS + fusion Wi-Fi Box / BLE local.
  - Distance domicile, **temps de trajet estimé (OSRM)**, direction (`home` / `towards` / `away` / `stationary`), géocodage d'adresse (OpenStreetMap).
  - Détection de conduite & mémorisation automatique du lieu de stationnement + km du jour + Last Known Location persistée.
  - Pré-arrivée prédictive (`domolink_localiser_approaching`), alertes d'oubli, alertes zones et batterie faible hors domicile.
- **4 sources multi-comptes** :
  - **Pont Home Assistant** (`person.*`, `device_tracker.*`, iCloud3, Companion App, BLE/Bermuda).
  - **Apple Localiser direct** (Apple ID + 2FA, *Play Sound*, *Lost Mode*).
  - **Google Find Hub** (Android, Wear OS, Pebblebee, Chipolo, Moto Tag + *Play Sound*).
  - **AirTags & Objets Find My** (Webhook sécurisé `/api/domolink_localiser/airtags` + script compagnon macOS inclus dans `companion_macos/`).

## 📦 Installation via HACS / Marketplace

1. Ajoutez le dépôt personnalisé : `https://github.com/SocrateMobile/DomoLink-Localiser` (catégorie **Intégration**).
2. Installez **DomoLink Localiser** et redémarrez Home Assistant.
3. Allez dans **Paramètres → Appareils et services → Ajouter une intégration → DomoLink Localiser**.
