/**
 * DomoLink Localiser — Interface copie conforme Apple Localiser + Google Find Hub
 * Custom Web Component <domolink-localiser-panel>
 */

function esc(s) {
  if (s === null || s === undefined) return "";
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtAgo(iso) {
  if (!iso) return "Jamais";
  try {
    const sec = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
    if (sec < 60) return "À l'instant";
    if (sec < 3600) return `Il y a ${Math.floor(sec / 60)} min`;
    if (sec < 86400) return `Il y a ${Math.floor(sec / 3600)} h`;
    return `Il y a ${Math.floor(sec / 86400)} j`;
  } catch (_e) {
    return "";
  }
}

const ECO_BADGE = {
  apple: { label: "Apple", icon: "", color: "#38bdf8" },
  google: { label: "Google", icon: "G", color: "#34d399" },
  airtag: { label: "AirTag", icon: "🏷️", color: "#a78bfa" },
  ble: { label: "BLE", icon: "ᛒ", color: "#60a5fa" },
  ha: { label: "HA", icon: "🏠", color: "#94a3b8" },
};

const DIR_LABELS = {
  home: "Au domicile",
  towards: "Vers la maison",
  away: "S'éloigne",
  stationary: "Immobile",
};

const MAP_TILES = {
  auto: null,
  light: {
    url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    attr: "© OpenStreetMap contributors",
    darkFilter: false,
  },
  dark: {
    url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    attr: "© OpenStreetMap contributors",
    darkFilter: true,
  },
  satellite: {
    url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    attr: "© Esri",
    darkFilter: false,
  },
};

let _leafletPromise = null;
function loadLeaflet() {
  if (window.L) return Promise.resolve(window.L);
  if (_leafletPromise) return _leafletPromise;
  _leafletPromise = new Promise((resolve, reject) => {
    const sc = document.createElement("script");
    sc.src = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js";
    sc.onload = () => resolve(window.L);
    sc.onerror = reject;
    document.head.appendChild(sc);
  });
  return _leafletPromise;
}

class DomoLinkLocaliserPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._data = null;
    this._tab = "person"; // person | device | item | zones
    this._selectedUid = null;
    this._showHistory = false;
    this._mapStyle = "auto"; // auto | light | dark | satellite
    this._search = "";
    this._toast = "";
    this._toastTimer = null;
    this._map = null;
    this._tileLayer = null;
    this._layerGroup = null;
    this._themePref = "auto";
    try {
      this._themePref = localStorage.getItem("domolink_localiser_theme") || "auto";
    } catch (_e) {}
    this._pollTimer = null;
  }

  connectedCallback() {
    this._pollTimer = setInterval(() => this.fetchDashboard(true), 20000);
  }

  disconnectedCallback() {
    if (this._pollTimer) clearInterval(this._pollTimer);
    if (this._map) {
      this._map.remove();
      this._map = null;
    }
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    this._applyTheme();
    if (first) {
      this._initShell();
      this.fetchDashboard();
    }
  }

  _effectiveTheme() {
    if (this._themePref === "light") return "light";
    if (this._themePref === "dark") return "dark";
    return this._hass?.themes?.darkMode === false ? "light" : "dark";
  }

  _applyTheme() {
    this.setAttribute("data-theme", this._effectiveTheme());
    this._updateTileLayer();
  }

  _themeLabel() {
    if (this._themePref === "light") return "☀️ Clair";
    if (this._themePref === "dark") return "🌙 Sombre";
    return "🌓 Auto";
  }

  showToast(msg) {
    this._toast = msg;
    const el = this.shadowRoot?.getElementById("toast-box");
    if (el) {
      el.textContent = msg;
      el.style.display = "block";
    }
    if (this._toastTimer) clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => {
      this._toast = "";
      const e2 = this.shadowRoot?.getElementById("toast-box");
      if (e2) e2.style.display = "none";
    }, 4000);
  }

  async fetchDashboard(silent = false) {
    if (!this._hass) return;
    try {
      this._data = await this._hass.callWS({ type: "domolink_localiser/dashboard" });
      this._renderSidebar();
      await this._ensureMapAndDraw();
    } catch (err) {
      if (!silent) this.showToast(`Erreur chargement : ${err?.message || err}`);
    }
  }

  async runAction(action, uid = "", params = {}, okMsg = "Action exécutée") {
    if (!this._hass) return;
    try {
      const res = await this._hass.callWS({
        type: "domolink_localiser/action",
        action,
        uid,
        params,
      });
      if (res && res.dashboard) this._data = res.dashboard;
      this.showToast(okMsg);
      this._renderSidebar();
      await this._ensureMapAndDraw();
    } catch (err) {
      this.showToast(`❌ ${err?.message || err}`);
    }
  }

  _initShell() {
    this.shadowRoot.innerHTML = `
      <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
      <style>
        :host {
          display: block; height: 100vh; width: 100%; overflow: hidden;
          font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Segoe UI", Roboto, sans-serif;
          background: #0b1120; color: #f1f5f9;
        }
        :host([data-theme="light"]) { background: #eef2f6; color: #0f172a; }
        * { box-sizing: border-box; }
        .layout { display: grid; grid-template-columns: 375px 1fr; height: 100vh; width: 100%; }
        @media (max-width: 900px) {
          .layout { grid-template-columns: 1fr; grid-template-rows: 50vh 50vh; }
          .sidebar { order: 2; }
        }
        .sidebar {
          display: flex; flex-direction: column; height: 100%; overflow: hidden;
          background: rgba(15, 23, 42, 0.94); border-right: 1px solid rgba(148, 163, 184, 0.16);
          backdrop-filter: blur(18px); z-index: 10;
        }
        :host([data-theme="light"]) .sidebar {
          background: rgba(255, 255, 255, 0.94); border-right-color: rgba(15, 23, 42, 0.10);
        }
        .sb-head {
          padding: 14px 16px 10px; border-bottom: 1px solid rgba(148, 163, 184, 0.12);
          display: flex; align-items: center; justify-content: space-between; gap: 8px;
        }
        .sb-brand { display: flex; align-items: center; gap: 10px; }
        .radar-dot {
          width: 34px; height: 34px; border-radius: 10px; display: flex; align-items: center; justify-content: center;
          background: linear-gradient(135deg, #22c55e, #0ea5e9); color: #fff; font-size: 17px;
          box-shadow: 0 0 14px rgba(34, 197, 94, 0.45);
        }
        .sb-title { font-weight: 800; font-size: 1.05rem; letter-spacing: -0.02em; }
        .sb-sub { font-size: 0.72rem; color: #94a3b8; }
        .head-btns { display: flex; gap: 6px; }
        .icon-btn {
          border: 1px solid rgba(148, 163, 184, 0.22); background: rgba(30, 41, 59, 0.7); color: #f8fafc;
          border-radius: 8px; padding: 5px 9px; font-size: 0.76rem; font-weight: 600; cursor: pointer;
        }
        :host([data-theme="light"]) .icon-btn { background: #f8fafc; color: #0f172a; border-color: rgba(15, 23, 42, 0.15); }
        .search-wrap { padding: 10px 14px 6px; }
        .search-inp {
          width: 100%; padding: 8px 12px; border-radius: 10px; font-size: 0.83rem;
          border: 1px solid rgba(148, 163, 184, 0.22); background: rgba(30, 41, 59, 0.65); color: #f8fafc;
        }
        :host([data-theme="light"]) .search-inp { background: #f1f5f9; color: #0f172a; border-color: rgba(15, 23, 42, 0.12); }

        .sb-list { flex: 1; overflow-y: auto; padding: 6px 10px 12px; display: flex; flex-direction: column; gap: 7px; }
        .item-row {
          display: flex; align-items: center; gap: 11px; padding: 10px 12px; border-radius: 13px;
          background: rgba(30, 41, 59, 0.45); border: 1px solid transparent; cursor: pointer; transition: all .15s;
        }
        .item-row:hover { background: rgba(56, 189, 248, 0.12); }
        .item-row.selected { border-color: #38bdf8; background: rgba(56, 189, 248, 0.16); }
        :host([data-theme="light"]) .item-row { background: #f8fafc; }
        :host([data-theme="light"]) .item-row.selected { background: #eff6ff; border-color: #2563eb; }

        .avatar {
          width: 42px; height: 42px; border-radius: 50%; flex-shrink: 0;
          display: flex; align-items: center; justify-content: center; font-size: 18px; font-weight: 800;
          background: linear-gradient(135deg, #1e293b, #334155); color: #f8fafc; overflow: hidden;
          border: 2px solid #22c55e; box-shadow: 0 0 10px rgba(34, 197, 94, 0.3);
        }
        .avatar.offline { border-color: #64748b; box-shadow: none; opacity: 0.7; }
        .avatar.alert { border-color: #ef4444; box-shadow: 0 0 12px rgba(239, 68, 68, 0.45); }
        .avatar img { width: 100%; height: 100%; object-fit: cover; }

        .row-mid { flex: 1; min-width: 0; }
        .row-name { font-weight: 700; font-size: 0.9rem; display: flex; align-items: center; gap: 5px; }
        .row-addr { font-size: 0.76rem; color: #94a3b8; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 2px; }
        .row-right { text-align: right; flex-shrink: 0; }
        .dist-txt { font-size: 0.8rem; font-weight: 700; color: #38bdf8; }
        .bat-txt { font-size: 0.72rem; color: #94a3b8; margin-top: 2px; }
        .eco-pill { font-size: 0.65rem; font-weight: 700; padding: 1px 6px; border-radius: 999px; background: rgba(56, 189, 248, 0.16); color: #38bdf8; }

        .detail-card {
          margin: 4px 10px 8px; padding: 12px; border-radius: 14px;
          background: rgba(15, 23, 42, 0.92); border: 1px solid rgba(56, 189, 248, 0.35);
        }
        :host([data-theme="light"]) .detail-card { background: #ffffff; border-color: rgba(37, 99, 235, 0.25); box-shadow: 0 4px 14px rgba(15, 23, 42, 0.08); }
        .det-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 8px; }
        .det-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 6px; margin-bottom: 10px; font-size: 0.76rem; }
        .det-kv { background: rgba(30, 41, 59, 0.55); padding: 6px 8px; border-radius: 8px; }
        :host([data-theme="light"]) .det-kv { background: #f1f5f9; }
        .det-k { color: #94a3b8; font-size: 0.68rem; text-transform: uppercase; }
        .det-v { font-weight: 700; margin-top: 1px; }
        .det-actions { display: grid; grid-template-columns: repeat(2, 1fr); gap: 6px; }
        .act-btn {
          padding: 7px 8px; border-radius: 9px; font-size: 0.76rem; font-weight: 700; cursor: pointer;
          border: 1px solid rgba(148, 163, 184, 0.22); background: rgba(30, 41, 59, 0.8); color: #f8fafc;
          text-align: center; text-decoration: none; display: inline-flex; align-items: center; justify-content: center; gap: 5px;
        }
        .act-btn.primary { background: #2563eb; border-color: #2563eb; color: #fff; }
        .act-btn.danger { background: #dc2626; border-color: #dc2626; color: #fff; }
        .act-btn.active { background: #0284c7; border-color: #38bdf8; color: #fff; }
        :host([data-theme="light"]) .act-btn { background: #f1f5f9; color: #0f172a; border-color: rgba(15, 23, 42, 0.14); }
        :host([data-theme="light"]) .act-btn.primary { background: #2563eb; color: #fff; }
        :host([data-theme="light"]) .act-btn.danger { background: #dc2626; color: #fff; }

        .tabbar {
          display: grid; grid-template-columns: repeat(4, 1fr);
          border-top: 1px solid rgba(148, 163, 184, 0.16);
          background: rgba(11, 17, 32, 0.96); padding: 6px 4px;
        }
        :host([data-theme="light"]) .tabbar { background: #ffffff; border-top-color: rgba(15, 23, 42, 0.10); }
        .tab-item {
          display: flex; flex-direction: column; align-items: center; gap: 2px;
          background: none; border: none; color: #94a3b8; cursor: pointer; padding: 5px 2px;
          font-size: 0.7rem; font-weight: 600; border-radius: 8px;
        }
        .tab-item.active { color: #38bdf8; }
        :host([data-theme="light"]) .tab-item.active { color: #2563eb; }
        .tab-ico { font-size: 1.15rem; }

        .map-pane { position: relative; height: 100%; width: 100%; }
        #map-canvas { height: 100%; width: 100%; z-index: 1; }
        #map-canvas.map-dark-tiles .leaflet-tile-pane {
          filter: invert(100%) hue-rotate(180deg) brightness(92%) contrast(92%) saturate(85%);
        }
        .map-controls {
          position: absolute; top: 14px; right: 14px; z-index: 500;
          display: flex; gap: 6px; flex-wrap: wrap;
        }
        .map-pill {
          padding: 7px 11px; border-radius: 10px; font-size: 0.78rem; font-weight: 700; cursor: pointer;
          background: rgba(15, 23, 42, 0.88); color: #f8fafc; border: 1px solid rgba(148, 163, 184, 0.25);
          backdrop-filter: blur(10px);
        }
        .map-pill.active { background: #2563eb; border-color: #38bdf8; }
        #toast-box {
          display: none; position: fixed; bottom: 20px; right: 20px; z-index: 9999;
          padding: 10px 15px; border-radius: 11px; font-size: 0.83rem; font-weight: 600;
          background: #0f172a; color: #f8fafc; border: 1px solid #38bdf8;
          box-shadow: 0 10px 26px rgba(0, 0, 0, 0.45);
        }
      </style>

      <div class="layout">
        <aside class="sidebar">
          <div class="sb-head">
            <div class="sb-brand">
              <div class="radar-dot">📡</div>
              <div>
                <div class="sb-title">DomoLink Localiser</div>
                <div class="sb-sub" id="sb-summary">Apple + Google + HA</div>
              </div>
            </div>
            <div class="head-btns">
              <button class="icon-btn" id="btn-locate-all" title="Forcer la localisation">🔄</button>
              <button class="icon-btn" id="btn-theme" title="Thème Auto / Clair / Sombre">${this._themeLabel()}</button>
            </div>
          </div>

          <div class="search-wrap">
            <input class="search-inp" id="search-inp" type="search" placeholder="Rechercher personne, appareil, AirTag…" />
          </div>

          <div class="sb-list" id="sb-list"></div>
          <div id="detail-slot"></div>

          <nav class="tabbar" id="tabbar">
            <button class="tab-item active" data-tab="person"><span class="tab-ico">👥</span><span>Personnes</span></button>
            <button class="tab-item" data-tab="device"><span class="tab-ico">📱</span><span>Appareils</span></button>
            <button class="tab-item" data-tab="item"><span class="tab-ico">🏷️</span><span>Objets</span></button>
            <button class="tab-item" data-tab="zones"><span class="tab-ico">📍</span><span>Zones</span></button>
          </nav>
        </aside>

        <main class="map-pane">
          <div id="map-canvas"></div>
          <div class="map-controls">
            <button class="map-pill active" data-mstyle="auto">🗺️ Plan</button>
            <button class="map-pill" data-mstyle="satellite">🛰️ Satellite</button>
            <button class="map-pill" id="btn-fit-all">⊕ Tout voir</button>
            <button class="map-pill" id="btn-fit-home">🏠 Domicile</button>
          </div>
        </main>
      </div>
      <div id="toast-box"></div>
    `;

    const root = this.shadowRoot;
    root.getElementById("btn-locate-all")?.addEventListener("click", () =>
      this.runAction("force_locate", "", {}, "📡 Localisation forcée lancée")
    );
    root.getElementById("btn-theme")?.addEventListener("click", () => {
      const order = ["auto", "light", "dark"];
      this._themePref = order[(order.indexOf(this._themePref) + 1) % order.length];
      try { localStorage.setItem("domolink_localiser_theme", this._themePref); } catch (_e) {}
      this._applyTheme();
      const b = root.getElementById("btn-theme");
      if (b) b.textContent = this._themeLabel();
    });
    root.getElementById("search-inp")?.addEventListener("input", (e) => {
      this._search = e.target.value || "";
      this._renderSidebar();
    });
    root.querySelectorAll("#tabbar .tab-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        this._tab = btn.dataset.tab || "person";
        root.querySelectorAll("#tabbar .tab-item").forEach((b) =>
          b.classList.toggle("active", b.dataset.tab === this._tab)
        );
        this._renderSidebar();
      });
    });
    root.querySelectorAll("[data-mstyle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        this._mapStyle = btn.dataset.mstyle || "auto";
        root.querySelectorAll("[data-mstyle]").forEach((b) =>
          b.classList.toggle("active", b.dataset.mstyle === this._mapStyle)
        );
        this._updateTileLayer();
      });
    });
    root.getElementById("btn-fit-all")?.addEventListener("click", () => this._fitAllMarkers());
    root.getElementById("btn-fit-home")?.addEventListener("click", () => {
      const h = this._data?.home;
      if (h && this._map) this._map.setView([h.latitude, h.longitude], 16);
    });
  }

  _renderSidebar() {
    const root = this.shadowRoot;
    const d = this._data || { entities: [], zones: [], counts: {} };
    const c = d.counts || {};
    const sumEl = root.getElementById("sb-summary");
    if (sumEl) {
      sumEl.textContent = `${c.persons || 0} pers. • ${c.devices || 0} app. • ${c.items || 0} objets`;
    }

    const listEl = root.getElementById("sb-list");
    const detEl = root.getElementById("detail-slot");
    if (!listEl || !detEl) return;

    if (this._tab === "zones") {
      detEl.innerHTML = "";
      const zones = d.zones || [];
      listEl.innerHTML = zones.length === 0
        ? `<div style="padding:20px;color:#94a3b8;text-align:center">Aucune zone Home Assistant trouvée.</div>`
        : zones.map((z) => `
          <div class="item-row zone-row" data-lat="${z.latitude}" data-lon="${z.longitude}">
            <div class="avatar">${z.is_home ? "🏠" : "📍"}</div>
            <div class="row-mid">
              <div class="row-name">${esc(z.name)}</div>
              <div class="row-addr">Rayon : ${Math.round(z.radius)} m • ${z.latitude.toFixed(4)}, ${z.longitude.toFixed(4)}</div>
            </div>
          </div>
        `).join("");
      listEl.querySelectorAll(".zone-row").forEach((el) => {
        el.addEventListener("click", () => {
          if (this._map) this._map.setView([Number(el.dataset.lat), Number(el.dataset.lon)], 16);
        });
      });
      return;
    }

    const q = this._search.trim().toLowerCase();
    const filtered = (d.entities || []).filter((e) => {
      if (e.category !== this._tab) return false;
      if (q && !`${e.name} ${e.address || ""} ${e.ecosystem} ${e.device_model || ""}`.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });

    listEl.innerHTML = filtered.length === 0
      ? `<div style="padding:22px;color:#94a3b8;text-align:center;font-size:0.84rem">Aucun élément dans cet onglet.</div>`
      : filtered.map((e) => {
        const eco = ECO_BADGE[e.ecosystem] || ECO_BADGE.ha;
        const hasAlert = e.left_behind_alert || e.low_battery_away || e.lost_mode_active;
        const avCls = hasAlert ? "alert" : (!e.online ? "offline" : "");
        const initials = (e.extra?.emoji) || (e.name || "?").slice(0, 2).toUpperCase();
        const distLabel = e.zone === "home"
          ? "Domicile"
          : e.distance_home_km != null
            ? `${e.distance_home_km} km${e.eta_home_min ? ` · ${e.eta_home_min}m` : ""}`
            : "—";
        return `
          <div class="item-row ${this._selectedUid === e.uid ? "selected" : ""}" data-uid="${esc(e.uid)}">
            <div class="avatar ${avCls}">
              ${e.avatar_url ? `<img src="${esc(e.avatar_url)}" alt="" />` : esc(initials)}
            </div>
            <div class="row-mid">
              <div class="row-name">
                <span>${esc(e.name)}</span>
                <span class="eco-pill" style="color:${eco.color}">${esc(eco.icon)} ${esc(eco.label)}</span>
                ${e.is_driving ? `<span>🚗</span>` : ""}
                ${e.approaching_home ? `<span>🎯</span>` : ""}
                ${e.is_private ? `<span>🕵️</span>` : ""}
                ${hasAlert ? `<span>⚠️</span>` : ""}
              </div>
              <div class="row-addr">${esc(e.address || e.zone || "Position inconnue")} • ${esc(fmtAgo(e.last_seen_iso))}</div>
            </div>
            <div class="row-right">
              <div class="dist-txt">${esc(distLabel)}</div>
              <div class="bat-txt">${e.battery_pct != null ? `${e.battery_charging ? "⚡" : "🔋"} ${e.battery_pct}%` : ""}</div>
            </div>
          </div>
        `;
      }).join("");

    listEl.querySelectorAll(".item-row[data-uid]").forEach((row) => {
      row.addEventListener("click", () => {
        const uid = row.dataset.uid;
        this._selectedUid = this._selectedUid === uid ? null : uid;
        this._renderSidebar();
        const ent = (this._data?.entities || []).find((x) => x.uid === this._selectedUid);
        if (ent && ent.latitude != null && ent.longitude != null && this._map) {
          this._map.setView([ent.latitude, ent.longitude], 16);
        }
        this._drawMarkers();
      });
    });

    const sel = (d.entities || []).find((x) => x.uid === this._selectedUid);
    if (!sel) {
      detEl.innerHTML = "";
      return;
    }

    const hasPos = sel.latitude != null && sel.longitude != null;
    const mapsUrl = hasPos ? `https://maps.google.com/?q=${sel.latitude},${sel.longitude}` : "";
    const appleUrl = hasPos ? `https://maps.apple.com/?daddr=${sel.latitude},${sel.longitude}` : "";
    detEl.innerHTML = `
      <div class="detail-card">
        <div class="det-head">
          <div>
            <div style="font-weight:800;font-size:0.95rem">${esc(sel.name)}</div>
            <div style="font-size:0.74rem;color:#94a3b8">${esc(sel.device_model || sel.ecosystem)} • ${esc(DIR_LABELS[sel.direction] || sel.direction)}</div>
          </div>
          <button class="icon-btn" id="btn-close-det">✕</button>
        </div>

        <div class="det-grid">
          <div class="det-kv"><div class="det-k">Distance / ETA</div><div class="det-v">${sel.distance_home_km != null ? `${sel.distance_home_km} km` : "—"}${sel.eta_home_min ? ` (${sel.eta_home_min} min)` : ""}</div></div>
          <div class="det-kv"><div class="det-k">Trajet du jour</div><div class="det-v">${sel.daily_distance_km || 0} km${sel.speed_kmh > 3 ? ` · ${sel.speed_kmh} km/h` : ""}</div></div>
          ${sel.parked_address ? `<div class="det-kv" style="grid-column:span 2"><div class="det-k">🅿️ Stationnement mémorisé</div><div class="det-v">${esc(sel.parked_address)}</div></div>` : ""}
        </div>

        <div class="det-actions">
          ${sel.supports_play_sound ? `<button class="act-btn primary" id="act-sound">🔔 Faire sonner</button>` : ""}
          ${hasPos ? `<a class="act-btn" href="${esc(mapsUrl)}" target="_blank" rel="noopener">🧭 Google Maps</a>` : ""}
          ${hasPos ? `<a class="act-btn" href="${esc(appleUrl)}" target="_blank" rel="noopener"> Plans</a>` : ""}
          <button class="act-btn ${this._showHistory ? "active" : ""}" id="act-hist">📍 Historique (${(sel.history || []).length})</button>
          <button class="act-btn ${sel.left_behind_enabled ? "active" : ""}" id="act-lb">⚠️ Oubli : ${sel.left_behind_enabled ? "ON" : "OFF"}</button>
          <button class="act-btn ${sel.is_private ? "active" : ""}" id="act-priv">🕵️ Privé : ${sel.is_private ? "ON" : "2h"}</button>
          ${sel.supports_lost_mode ? `<button class="act-btn danger" id="act-lost">🔒 ${sel.lost_mode_active ? "Stop Perdu" : "Mode Perdu"}</button>` : ""}
          <button class="act-btn" id="act-checkin">✅ Check-in</button>
          <button class="act-btn danger" id="act-sos">🚨 SOS</button>
        </div>
      </div>
    `;

    detEl.querySelector("#btn-close-det")?.addEventListener("click", () => {
      this._selectedUid = null;
      this._renderSidebar();
      this._drawMarkers();
    });
    detEl.querySelector("#act-sound")?.addEventListener("click", () =>
      this.runAction("play_sound", sel.uid, {}, `🔔 Sonnerie envoyée à ${sel.name}`)
    );
    detEl.querySelector("#act-hist")?.addEventListener("click", () => {
      this._showHistory = !this._showHistory;
      this._renderSidebar();
      this._drawMarkers();
    });
    detEl.querySelector("#act-lb")?.addEventListener("click", () =>
      this.runAction("set_left_behind", sel.uid, { enabled: !sel.left_behind_enabled }, "Alerte d'oubli mise à jour")
    );
    detEl.querySelector("#act-priv")?.addEventListener("click", () =>
      this.runAction("set_privacy", sel.uid, { duration_minutes: sel.is_private ? 0 : 120 }, sel.is_private ? "Mode Privé désactivé" : "🕵️ Mode Privé activé pour 2h")
    );
    detEl.querySelector("#act-lost")?.addEventListener("click", () =>
      this.runAction("lost_mode", sel.uid, { enabled: !sel.lost_mode_active }, sel.lost_mode_active ? "Mode Perdu désactivé" : "🔒 Mode Perdu activé")
    );
    detEl.querySelector("#act-checkin")?.addEventListener("click", () =>
      this.runAction("checkin_sos", sel.uid, { sos: false }, `✅ Check-in envoyé pour ${sel.name}`)
    );
    detEl.querySelector("#act-sos")?.addEventListener("click", () =>
      this.runAction("checkin_sos", sel.uid, { sos: true }, `🚨 Alerte SOS envoyée pour ${sel.name}`)
    );
  }

  _updateTileLayer() {
    if (!this._map || !window.L) return;
    const styleKey = this._mapStyle === "auto" ? this._effectiveTheme() : this._mapStyle;
    const spec = MAP_TILES[styleKey] || MAP_TILES.dark;
    if (this._tileLayer) this._map.removeLayer(this._tileLayer);
    this._tileLayer = window.L.tileLayer(spec.url, { attribution: spec.attr, maxZoom: 19 }).addTo(this._map);
    const canvas = this.shadowRoot?.getElementById("map-canvas");
    if (canvas) {
      canvas.classList.toggle("map-dark-tiles", Boolean(spec.darkFilter));
    }
  }

  async _ensureMapAndDraw() {
    try {
      const L = await loadLeaflet();
      if (!this._map) {
        const container = this.shadowRoot.getElementById("map-canvas");
        if (!container) return;
        const h = this._data?.home;
        const center = h ? [h.latitude, h.longitude] : [48.8566, 2.3522];
        this._map = L.map(container, { zoomControl: true }).setView(center, 13);
        this._layerGroup = L.layerGroup().addTo(this._map);
        this._updateTileLayer();
        setTimeout(() => this._map && this._map.invalidateSize(), 200);
      }
      this._drawMarkers();
    } catch (_e) {
      // Offline environment without unpkg CDN: sidebar still fully functional
    }
  }

  _drawMarkers() {
    if (!this._map || !this._layerGroup || !window.L) return;
    const L = window.L;
    this._layerGroup.clearLayers();

    // Zones circles
    (this._data?.zones || []).forEach((z) => {
      L.circle([z.latitude, z.longitude], {
        radius: z.radius || 100,
        color: z.is_home ? "#22c55e" : "#38bdf8",
        fillColor: z.is_home ? "#22c55e" : "#38bdf8",
        fillOpacity: 0.12,
        weight: 1.5,
      }).addTo(this._layerGroup);
    });

    // Entity markers + optional history trail
    (this._data?.entities || []).forEach((e) => {
      if (e.latitude == null || e.longitude == null) return;
      const isSel = e.uid === this._selectedUid;
      if (e.accuracy && e.accuracy > 15 && e.accuracy < 400) {
        L.circle([e.latitude, e.longitude], {
          radius: e.accuracy,
          color: "#38bdf8",
          fillOpacity: 0.08,
          weight: 1,
        }).addTo(this._layerGroup);
      }

      const initials = (e.extra?.emoji) || (e.name || "?").slice(0, 2).toUpperCase();
      const borderCol = e.left_behind_alert || e.lost_mode_active ? "#ef4444" : (e.online ? "#22c55e" : "#64748b");
      const iconHtml = `
        <div style="width:${isSel ? 44 : 36}px;height:${isSel ? 44 : 36}px;border-radius:50%;background:#0f172a;color:#fff;
          border:3px solid ${borderCol};box-shadow:0 0 14px ${borderCol}88;display:flex;align-items:center;justify-content:center;
          font-weight:800;font-size:13px;overflow:hidden">
          ${e.avatar_url ? `<img src="${esc(e.avatar_url)}" style="width:100%;height:100%;object-fit:cover"/>` : esc(initials)}
        </div>
      `;
      const marker = L.marker([e.latitude, e.longitude], {
        icon: L.divIcon({ html: iconHtml, className: "", iconSize: [isSel ? 44 : 36, isSel ? 44 : 36], iconAnchor: [isSel ? 22 : 18, isSel ? 22 : 18] }),
      }).addTo(this._layerGroup);
      marker.bindTooltip(`${e.name}${e.battery_pct != null ? ` (${e.battery_pct}%)` : ""}`, { direction: "top" });
      marker.on("click", () => {
        this._selectedUid = e.uid;
        this._tab = e.category;
        this._renderSidebar();
        this._drawMarkers();
      });

      if (isSel && this._showHistory && Array.isArray(e.history) && e.history.length >= 2) {
        const coords = e.history.map((pt) => [pt.lat, pt.lon]);
        L.polyline(coords, { color: "#38bdf8", weight: 3.5, opacity: 0.85, dashArray: "6 6" }).addTo(this._layerGroup);
      }

      if (isSel && e.parked_lat != null && e.parked_lon != null) {
        L.marker([e.parked_lat, e.parked_lon], {
          icon: L.divIcon({
            html: `<div style="width:28px;height:28px;border-radius:50%;background:#2563eb;color:#fff;border:2px solid #fff;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:13px">P</div>`,
            className: "",
            iconSize: [28, 28],
            iconAnchor: [14, 14],
          }),
        })
          .bindTooltip(`🅿️ Garé : ${e.parked_address || "Parking mémorisé"}`)
          .addTo(this._layerGroup);
      }
    });
  }

  _fitAllMarkers() {
    if (!this._map || !window.L) return;
    const pts = (this._data?.entities || [])
      .filter((e) => e.latitude != null && e.longitude != null)
      .map((e) => [e.latitude, e.longitude]);
    if (pts.length > 0) {
      this._map.fitBounds(window.L.latLngBounds(pts).pad(0.2));
    }
  }
}

if (!customElements.get("domolink-localiser-panel")) {
  customElements.define("domolink-localiser-panel", DomoLinkLocaliserPanel);
}
