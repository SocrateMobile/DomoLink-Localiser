# 🏷️ Compagnon macOS — Synchronisation des AirTags vers DomoLink Localiser

Ce script léger lit les positions déjà déchiffrées localement par l'application **Localiser** sur votre Mac (`~/Library/Caches/com.apple.findmy.fmipcore/Items.data`) et les pousse en temps réel vers votre Home Assistant via le webhook sécurisé `/api/domolink_localiser/airtags`.

## Mise en place (2 minutes)

1. Dans Home Assistant, ajoutez une source **AirTags & Objets Find My (Webhook)** dans **DomoLink Localiser** et copiez le jeton secret `X-DomoLink-Token`.
2. Sur votre Mac, accordez **Accès complet au disque** à Terminal (ou Python) dans *Réglages Système → Confidentialité et sécurité*.
3. Testez manuellement :
   ```bash
   export HA_URL="http://192.168.1.215:8123"
   export DOMOLINK_AIRTAG_TOKEN="VOTRE_JETON"
   python3 domolink_airtag_sync.py
   ```
4. Automatisez toutes les 3 minutes via `crontab -e` :
   ```cron
   */3 * * * * HA_URL="http://192.168.1.215:8123" DOMOLINK_AIRTAG_TOKEN="VOTRE_JETON" /usr/bin/python3 /chemin/vers/domolink_airtag_sync.py >/dev/null 2>&1
   ```
