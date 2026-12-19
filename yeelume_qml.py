#!/usr/bin/env python3
"""
yeelume_qml.py — YeeLume, application QML (PySide6) pour contrôler les lampes Yeelight.

Lancement :  python3 yeelume_qml.py        (--smoke-test pour test headless)
UI        :  qml/main.qml + qml/ColorWheel.qml
Lib       :  yeelume.py (protocole + découverte)

Architecture anti-freeze :
  - AUCUNE I/O réseau sur le thread principal (connexions en pool de threads)
  - AUCUN signal Qt émis depuis un thread (bug PySide6 : émettre vers le modèle/QML
    depuis un thread Python fait spinner le thread principal). Toutes les infos
    remontent via une queue.Queue consommée par un QTimer sur le thread principal,
    qui est le SEUL à émettre dataChanged / modelReset / statusMessage.
  - l'app ignore SIGTSTP/SIGTTIN/SIGTTOU (pas de freeze par job control terminal)
"""
import colorsys
import json
import math
import os
import queue
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import (QObject, Slot, Signal, QAbstractListModel, QModelIndex,
                            Qt, QTimer, QUrl, Property)
from PySide6.QtGui import QGuiApplication, QColor, QPalette, QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

from yeelume import Bulb, BulbError, discover, load_config, save_config

APP_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_PNG = os.path.expanduser("~/.local/share/icons/yeelume.png")
FLOW_DISCO = "800, 2, 5700, 100, 800, 2, 16711680, 100, 800, 2, 65280, 100, 800, 2, 255, 100"
CONNECT_TIMEOUT = 2.5
PROPS_REFRESH = ["power", "bright", "color_mode", "ct", "rgb", "hue", "sat", "name", "model", "fw_ver", "flowing", "flow_params", "delayoff"]
UI_TICK_MS = 250

ROLES = ["name", "host", "online", "power", "bright", "hex", "ct", "hue", "sat", "colorMode", "model"]
ROLE_KEYS = {Qt.UserRole + 1 + i: r.encode() for i, r in enumerate(ROLES)}

TRANSLATIONS = {
    "fr": {
        "search": "🔍 Rechercher", "all_on": "Tout ON", "all_off": "Tout OFF",
        "tab_bulbs": "💡 Lampes", "tab_rooms": "🚪 Rooms",
        "new_room": "＋ Nouvelle room",
        "offline": "hors ligne", "on": "ON", "off": "OFF", "rename": "Renommer", "model": "modèle",
        "edit": "✎ Modifier", "delete": "Supprimer",
        "room_on": "Room ON", "room_off": "Room OFF",
        "del_room_tip": "Supprimer la room", "del_room_title": "Supprimer la room « {n} » ?",
        "del_room_msg": "La room « {n} » sera supprimée (les lampes elles-mêmes ne sont pas touchées).",
        "room_name_required": "Hé ! Il faut un nom pour créer ou modifier une room 🙂",
        "ok": "OK", "cancel": "Annuler",
        "about": "À propos", "made_by": "par Valentin Anfossi",
        "mode_ct": "Mode température (CT)", "mode_rgb": "Mode couleur (RGB/HSV)",
        "flow_btn": "🌈 Flow", "auto_off": "Extinction auto", "minutes": "min",
        "delayoff_set": "{name} → extinction auto dans {m} min",
        "no_rooms": "Aucune room\nCrée-en une avec ＋", "bulbs_unit": "lampe(s)",
        "brightness": "Luminosité", "brightness_room": "Luminosité de la room",
        "temp": "Température", "temp_emulated": "(émulée)", "temp_room": "Température de la room",
        "quick_colors": "Couleurs rapides",
        "settings": "⚙️ Paramètres", "back": "💡 Retour", "general": "Général", "language": "Langue",
        "new_room_title": "Nouvelle room", "edit_room_title": "Modifier « {n} »",
        "room_name_ph": "Nom de la room (ex: Salon)", "emoji_label": "Emoji de la room :",
        "bulbs_in_room": "Lampes dans la room :",
        "connected": "{name} ({host}) connectée", "unreachable": "{name} ({ip}) : injoignable",
        "scan": "Scan du réseau…", "scan_result": "{online} en ligne · {total} au total",
        "scan_new": " · {n} nouvelle(s) trouvée(s)", "offline_msg": "{name} ({host}) est hors ligne",
        "unknown_bulb": "Lampe inconnue", "renamed": "{host} → « {name} »",
        "room_exists": "La room « {name} » existe déjà",
        "room_created": "Room « {name} » créée ({n} lampe(s))",
        "room_updated": "Room « {name} » mise à jour", "room_deleted": "Room « {name} » supprimée",
        "power_on": "{name} → ON", "power_off": "{name} → OFF", "toggle": "{name} → toggle",
        "bright_set": "{name} → {v} %", "color_set": "{name} → {c}",
        "ct_set": "{name} → {k} K", "ct_emulated": "{name} → {k} K (émulé en RGB #{c})",
        "flow_on": "{name} → flow ON", "flow_off": "{name} → flow OFF",
        "lang_saved": "Langue enregistrée : {lang}",
        "add_lamp": "＋ Ajouter une lampe",
        "prov_title": "Ajouter une lampe (provisionnement WiFi)",
        "prov_hint": "Reset la lampe (5× on/off) pour qu'elle diffuse un WiFi « yeelink-* », puis scanne.",
        "prov_note": "⚠️ Se connecter à l'AP de la lampe coupe ton WiFi temporairement.",
        "prov_scan": "Scanner les AP", "prov_no_ap": "Aucun AP yeelink trouvé — la lampe est-elle en mode setup ?",
        "prov_join": "Se connecter à cet AP",
        "prov_ssid": "Nom de TON WiFi (SSID)", "prov_psk": "Mot de passe WiFi",
        "prov_reconnect_ph": "Connexion WiFi à réactiver après (nmcli, optionnel)",
        "prov_start": "Provisionner",
        "prov_joining": "→ connexion à l'AP « {ssid} »…",
        "prov_joined": "✓ connecté à l'AP de la lampe (IP estimée: {ip})",
        "prov_running": "→ handshake miIO vers {ip}:54321…",
        "prov_reconnected": "✓ reconnecté à « {name} »",
        "refresh": "Rafraîchir",
        "no_bulbs": "Aucune lampe\nClique sur 🔄 Rafraîchir",
        "prov_pair": "Appairer",
        "prov_wait": "Appairage en cours…",
        "prov_success": "✓ Lampe appairée ! LAN Control activé, elle rejoint ton WiFi…",
        "prov_done_fail": "✗ Échec de l'appairage — voir le log ci-dessous.",
        "prov_close": "Fermer",
        "prov_conn_ap": "Connecté à l'AP de la lampe (IP: {ip})",
        "prov_step_wifi": "Renseigne TON WiFi, puis appaire :",
        "migrated": "💡 « {n} » retrouvée : IP {old} → {new} (entrée migrée)",
        "dup_name": "⚠️ nom « {n} » en double : {ips} — nettoie avec 🗑 si besoin",
    },
    "en": {
        "search": "🔍 Search", "all_on": "All ON", "all_off": "All OFF",
        "tab_bulbs": "💡 Bulbs", "tab_rooms": "🚪 Rooms",
        "new_room": "＋ New room", "no_bulbs": "No bulb\nClick 🔄 Refresh",
        "offline": "offline", "on": "ON", "off": "OFF", "rename": "Rename", "model": "model",
        "edit": "✎ Edit", "delete": "Delete",
        "room_on": "Room ON", "room_off": "Room OFF",
        "del_room_tip": "Delete room", "del_room_title": "Delete room « {n} »?",
        "del_room_msg": "Room « {n} » will be deleted (the lamps themselves are not touched).",
        "room_name_required": "Hey! A name is required to create or edit a room 🙂",
        "ok": "OK", "cancel": "Cancel",
        "about": "About", "made_by": "by Valentin Anfossi",
        "mode_ct": "Color temperature mode (CT)", "mode_rgb": "Color mode (RGB/HSV)",
        "flow_btn": "🌈 Flow", "auto_off": "Auto-off", "minutes": "min",
        "delayoff_set": "{name} → auto-off in {m} min",
        "no_rooms": "No room\nCreate one with ＋", "bulbs_unit": "bulb(s)",
        "brightness": "Brightness", "brightness_room": "Room brightness",
        "temp": "Temperature", "temp_emulated": "(emulated)", "temp_room": "Room temperature",
        "quick_colors": "Quick colors",
        "settings": "⚙️ Settings", "back": "💡 Back", "general": "General", "language": "Language",
        "new_room_title": "New room", "edit_room_title": "Edit « {n} »",
        "room_name_ph": "Room name (e.g. Living room)", "emoji_label": "Room emoji:",
        "bulbs_in_room": "Bulbs in room:",
        "connected": "{name} ({host}) connected", "unreachable": "{name} ({ip}): unreachable",
        "scan": "Scanning network…", "scan_result": "{online} online · {total} total",
        "scan_new": " · {n} newly found", "offline_msg": "{name} ({host}) is offline",
        "unknown_bulb": "Unknown bulb", "renamed": "{host} → « {name} »",
        "room_exists": "Room « {name} » already exists",
        "room_created": "Room « {name} » created ({n} bulb(s))",
        "room_updated": "Room « {name} » updated", "room_deleted": "Room « {name} » deleted",
        "power_on": "{name} → ON", "power_off": "{name} → OFF", "toggle": "{name} → toggle",
        "bright_set": "{name} → {v}%", "color_set": "{name} → {c}",
        "ct_set": "{name} → {k} K", "ct_emulated": "{name} → {k} K (emulated as RGB #{c})",
        "flow_on": "{name} → flow ON", "flow_off": "{name} → flow OFF",
        "lang_saved": "Language saved: {lang}",
        "add_lamp": "＋ Add a lamp",
        "prov_title": "Add a lamp (WiFi provisioning)",
        "prov_hint": "Factory-reset the lamp (5× on/off) until it broadcasts a « yeelink-* » WiFi, then scan.",
        "prov_note": "⚠️ Connecting to the lamp's AP drops your WiFi temporarily.",
        "prov_scan": "Scan APs", "prov_no_ap": "No yeelink AP found — is the lamp in setup mode?",
        "prov_join": "Connect to this AP",
        "prov_ssid": "Your WiFi name (SSID)", "prov_psk": "WiFi password",
        "prov_reconnect_ph": "WiFi connection to restore afterwards (nmcli, optional)",
        "prov_start": "Provision",
        "prov_joining": "→ connecting to AP « {ssid} »…",
        "prov_joined": "✓ connected to the lamp's AP (estimated IP: {ip})",
        "prov_running": "→ miIO handshake to {ip}:54321…",
        "prov_reconnected": "✓ reconnected to « {name} »",
        "refresh": "Refresh",
        "prov_pair": "Pair",
        "prov_wait": "Pairing…",
        "prov_success": "✓ Lamp paired! LAN Control ON, joining your WiFi…",
        "prov_done_fail": "✗ Pairing failed — see log below.",
        "prov_close": "Close",
        "prov_conn_ap": "Connected to the lamp's AP (IP: {ip})",
        "prov_step_wifi": "Enter YOUR WiFi, then pair:",
        "migrated": "💡 « {n} » found again: IP {old} → {new} (entry migrated)",
        "dup_name": "⚠️ duplicate name « {n} »: {ips} — clean up with 🗑 if needed",
    },
}


def _int_or(v, default):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def display_hex(p):
    """Couleur d'affichage : en mode CT (color_mode=1) on calcule le blanc depuis
    la température (Kelvin→RGB), sinon on prend le rgb brut."""
    if _int_or(p.get("color_mode"), 0) == 1:
        ct = _int_or(p.get("ct"), 4000)
        if str(p.get("model") or "").startswith("strip"):
            ct += Backend.STRIP_CT_OFFSET_K   # même décalage que l'émulation d'envoi
        r, g, b = Backend._kelvin_to_rgb(ct)
        return f"#{r:02X}{g:02X}{b:02X}"
    v = p.get("rgb")
    return f"#{int(v):06X}" if v not in (None, "") else "#FFFFFF"


class BulbModel(QAbstractListModel):
    """Lignes = dicts {"host", "name", "bulb": Bulb|None, "snap": dict}."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []

    def roleNames(self):
        return ROLE_KEYS

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role):
        if not index.isValid():
            return None
        key = ROLE_KEYS.get(role)
        if key is None:
            return None
        rec = self._rows[index.row()]
        b = rec["bulb"]
        p = b.props if b is not None else {}
        k = key.decode()
        if k == "name":
            return rec["name"]
        if k == "host":
            return rec["host"]
        if k == "online":
            return b is not None
        if k == "power":
            return p.get("power") == "on"
        if k == "bright":
            return _int_or(p.get("bright"), 100)
        if k == "hex":
            return display_hex(p)
        if k == "ct":
            return _int_or(p.get("ct"), 4000)
        if k == "hue":
            return _int_or(p.get("hue"), 0)
        if k == "sat":
            return _int_or(p.get("sat"), 100)
        if k == "colorMode":
            return _int_or(p.get("color_mode"), 0)
        if k == "model":
            return p.get("model", "")
        return None

    def set_rows(self, rows):
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def row_changed(self, row):
        self.dataChanged.emit(self.index(row), self.index(row), list(ROLE_KEYS.keys()))

    def find_row(self, host):
        for i, rec in enumerate(self._rows):
            if rec["host"] == host:
                return i
        return -1

    def row(self, i):
        return self._rows[i] if 0 <= i < len(self._rows) else None


class Backend(QObject):
    # émis UNIQUEMENT depuis le thread principal (dans _ui_tick)
    statusMessage = Signal(str)
    scanStarted = Signal()
    scanFinished = Signal()
    roomsChanged = Signal()
    # provisioning wizard
    provAps = Signal("QVariantList")
    provLog = Signal(str)
    provDone = Signal(bool, str)
    provBusy = Signal(bool)
    provApJoined = Signal(str)          # ip estimée de la lampe en mode AP
    provJoinDone = Signal(bool, str)
    quickColorsChanged = Signal("QVariantList")

    def __init__(self):
        super().__init__()
        self.model = BulbModel(self)
        self._pool = ThreadPoolExecutor(max_workers=8)
        self._notify_q = queue.Queue()   # items: ("status", msg) | ("ready", bulb) | ("found", [hosts])
        self._unsupported = set()   # (host, feature) marquées 'method not supported' en live
        self._rooms_snapshot = None
        self._load_from_config()
        # timer UI : seul endroit où l'on émet des signaux du modèle
        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(UI_TICK_MS)
        self._ui_timer.timeout.connect(self._ui_tick)
        self._ui_timer.start()

    # ---------- config / connexion (threads) ----------

    def _load_from_config(self):
        cfg = load_config()
        rows = [{"host": s["ip"], "name": s.get("name") or s["ip"], "bulb": None, "snap": None}
                for s in cfg.get("bulbs", [])]
        self.model.set_rows(rows)
        for rec in rows:
            self._pool.submit(self._connect, rec["host"], rec["name"])

    def _connect(self, ip, name):
        """Tourne dans le pool : ne bloque jamais le thread principal."""
        try:
            b = Bulb(ip, name=name, timeout=CONNECT_TIMEOUT)
        except Exception as e:
            self._notify_q.put(("status", self._tr("unreachable", name=name, ip=ip)))
            print(f"[qml] {ip}: {e}", file=sys.stderr)
            return
        # Le callback tourne dans le reader TCP : il ne fait que déposer un
        # message dans la queue, jamais de signal Qt depuis ce thread.
        b.add_disconnect_listener(self._on_bulb_disconnect)
        # le reader du Bulb met à jour b.props ; on ne fait que signaler "bulb prête"
        self._notify_q.put(("ready", b))

    def _on_bulb_disconnect(self, b):
        self._notify_q.put(("disconnected", b))

    # ---------- tick UI (thread principal) ----------

    def _ui_tick(self):
        # 1) draine la queue cross-thread
        while True:
            try:
                item = self._notify_q.get_nowait()
            except queue.Empty:
                break
            kind = item[0]
            if kind == "status":
                self.statusMessage.emit(item[1])
            elif kind == "ready":
                self._attach_bulb(item[1])
            elif kind == "disconnected":
                self._mark_offline(item[1])
            elif kind == "found":
                self._apply_found(item)
            elif kind == "refresh_row":
                self.model.row_changed(item[1])
            elif kind == "refresh_row":
                self.model.row_changed(item[1])
            elif kind == "quickcolors":
                self.quickColorsChanged.emit(item[1])
            elif kind == "aps":
                self.provAps.emit(item[1])
            elif kind == "prov_log":
                self.provLog.emit(item[1])
            elif kind == "prov_done":
                self.provDone.emit(item[1], item[2])
            elif kind == "prov_busy":
                self.provBusy.emit(item[1])
            elif kind == "prov_ap_joined":
                self.provApJoined.emit(item[1])
            elif kind == "prov_join_done":
                self.provJoinDone.emit(item[1], item[2])
        # 2) détecte les changements de props (notifications + get_props) et émet dataChanged
        for i, rec in enumerate(self.model._rows):
            b = rec["bulb"]
            if b is None:
                continue
            snap = rec.get("snap")
            if snap != b.props:
                rec["snap"] = dict(b.props)
                self.model.row_changed(i)
        # 3) détecte les changements de rooms dans la config
        rooms_sig = json.dumps(load_config().get("rooms", []), sort_keys=True, ensure_ascii=False)
        if rooms_sig != self._rooms_snapshot:
            self._rooms_snapshot = rooms_sig
            self.roomsChanged.emit()

    def _probe_support(self, b):
        """Sonde proactive du support de set_delayoff : on envoie set_delayoff 0
        (no-op, et seulement si aucun timer n'est actif) ; si le firmware répond
        'method not supported', la feature est marquée cachée d'emblée."""
        try:
            if b.props.get("delayoff") not in (None, "") and _int_or(b.props.get("delayoff"), 0) == 0:
                b.delayoff(0)
        except BulbError as e:
            if "not supported" in str(e).lower():
                self._unsupported.add((b.host, "delayoff"))
                row = self.model.find_row(b.host)
                if row >= 0:
                    self._notify_q.put(("refresh_row", row))

    def _mark_offline(self, b):
        row = self.model.find_row(b.host)
        if row < 0:
            return
        rec = self.model.row(row)
        # Une ancienne connexion ne doit jamais marquer offline son remplaçant.
        if rec["bulb"] is not b:
            return
        rec["bulb"] = None
        rec["snap"] = None
        self.model.row_changed(row)
        self.statusMessage.emit(self._tr("offline_msg", name=rec["name"], host=rec["host"]))

    def _attach_bulb(self, b):
        row = self.model.find_row(b.host)
        if row < 0 or not b.is_connected:
            return
        rec = self.model.row(row)
        rec["bulb"] = b
        rec["name"] = b.name
        rec["snap"] = None
        def init():
            b.get_props(PROPS_REFRESH)
            self._probe_support(b)
        self._pool.submit(self._safe, init)
        self.statusMessage.emit(self._tr("connected", name=b.name, host=b.host))

    def _apply_found(self, item):
        hosts, new_hosts = item[1], item[2]
        cfg = load_config()
        specs = cfg.get("bulbs", [])
        connected = {rec["host"]: rec["bulb"] for rec in self.model._rows if rec["bulb"] is not None}
        rows = []
        for spec in specs:
            ip = spec["ip"]
            b = connected.get(ip)
            rows.append({"host": ip, "name": spec.get("name") or ip, "bulb": b,
                         "snap": dict(b.props) if b is not None else None})
        self.model.set_rows(rows)
        for rec in rows:
            if rec["bulb"] is None:
                self._pool.submit(self._connect, rec["host"], rec["name"])
            else:
                self._pool.submit(self._safe, lambda b=rec["bulb"]: b.get_props(PROPS_REFRESH))
        online = sum(1 for rec in rows if rec["bulb"] is not None)
        self.scanFinished.emit()
        msg = self._tr("scan_result", online=online, total=len(rows))
        if new_hosts:
            msg += self._tr("scan_new", n=len(new_hosts))
        self.statusMessage.emit(msg)

    # ---------- utilitaires ----------

    def _safe(self, fn, msg=""):
        try:
            fn()
            if msg:
                self._notify_q.put(("status", msg))
        except BulbError as e:
            self._notify_q.put(("status", str(e)))

    def _row_bulb(self, row):
        rec = self.model.row(row)
        if rec is None:
            self._notify_q.put(("status", self._tr("unknown_bulb")))
            return None, None
        b = rec["bulb"]
        if b is None:
            self._notify_q.put(("status", self._tr("offline_msg", name=rec["name"], host=rec["host"])))
        return rec, b

    # ---------- émulation température pour les strips (RGB only) ----------

    # les strips rendent trop "chaud" à K égal : on décale de +1000 K pour que
    # la couleur émulée matche visuellement les ampoules color/colora
    STRIP_CT_OFFSET_K = 1000

    @staticmethod
    def _kelvin_to_rgb(k):
        """Approximation de Tanner Helland : Kelvin -> (r, g, b) 0-255."""
        t = max(1000, min(40000, k)) / 100.0
        if t <= 66:
            r = 255.0
        else:
            r = 329.698727446 * ((t - 60) ** -0.1332047592)
        if t <= 66:
            g = 99.4708025861 * math.log(t) - 161.1195681661
        else:
            g = 288.1221695283 * ((t - 60) ** -0.0755148492)
        if t >= 66:
            b = 255.0
        elif t <= 19:
            b = 0.0
        else:
            b = 138.5177312231 * math.log(t - 10) - 305.0447927307
        clamp = lambda x: max(0, min(255, int(round(x))))
        return clamp(r), clamp(g), clamp(b)

    # ---------- API QML ----------

    @Property(QObject, constant=True)
    def bulbsModel(self):
        return self.model

    @Property("QVariantList", notify=roomsChanged)
    def roomsList(self):
        return self.rooms()

    @Slot(str, result=int)
    def rowOfHost(self, host):
        return self.model.find_row(host)

    # ---------- préférences / i18n ----------

    languageChanged = Signal()

    def _tr(self, key, **kwargs):
        lang = load_config().get("language", "en")
        s = TRANSLATIONS.get(lang, TRANSLATIONS["en"]).get(key, key)
        return s.format(**kwargs) if kwargs else s

    @Slot(str, result=str)
    def t(self, key):
        return self._tr(key)

    @Property(str, notify=languageChanged)
    def lang(self):
        return load_config().get("language", "en")

    @Slot(result=str)
    def language(self):
        return load_config().get("language", "en")

    @Slot(str)
    def setLanguage(self, lang):
        cfg = load_config()
        cfg["language"] = lang
        save_config(cfg)
        self.languageChanged.emit()
        self._notify_q.put(("status", self._tr("lang_saved", lang=lang)))

    @Slot(int, result="QVariantMap")
    def bulbInfo(self, row):
        rec = self.model.row(row)
        if rec is None:
            return {}
        b = rec["bulb"]
        p = b.props if b is not None else {}
        return {
            "name": rec["name"],
            "host": rec["host"],
            "online": b is not None,
            "power": p.get("power") == "on",
            "bright": _int_or(p.get("bright"), 100),
            "hex": display_hex(p),
            "ct": _int_or(p.get("ct"), 4000),
            "hue": _int_or(p.get("hue"), 0),
            "sat": _int_or(p.get("sat"), 100),
            "colorMode": _int_or(p.get("color_mode"), 0),
            "model": p.get("model", ""),
            "flowing": _int_or(p.get("flowing"), 0),
            "delayoff": _int_or(p.get("delayoff"), 0),
            "supportsFlow": p.get("flowing") not in (None, "") and (rec["host"], "flow") not in self._unsupported,
            "supportsDelayoff": p.get("delayoff") not in (None, "") and (rec["host"], "delayoff") not in self._unsupported,
        }

    @Slot()
    def refresh(self):
        # refresh resynchronise le on/off + les flags de support (flow/delayoff) :
        # la couleur/temp/luminosité restent celles choisies par l'user
        for rec in self.model._rows:
            if rec["bulb"] is not None:
                def work(b=rec["bulb"]):
                    b.get_props(["power", "flowing", "delayoff"])
                    self._probe_support(b)
                self._pool.submit(self._safe, work)

    @Slot()
    def discover(self):
        self.scanStarted.emit()
        self.statusMessage.emit(self._tr("scan"))
        def work():
            cfg = load_config()
            found = discover(cfg.get("subnets", "auto"))
            known = {x["ip"]: x for x in cfg.get("bulbs", [])}
            orig_hosts = set(known)
            by_name = {}
            for ip, spec in known.items():
                nm = (spec.get("name") or "").strip().lower()
                if nm:
                    by_name.setdefault(nm, ip)
            merged, migrated, dup_warn = [], [], []
            for b in found:
                dev = (b.props.get("name") or "").strip().lower()
                spec = known.get(b.host)
                name = (spec or {}).get("name") or b.props.get("name") or b.host
                # même nom d'appareil qu'une entrée connue à une autre IP → la lampe
                # a changé d'IP (re-pairing, DHCP) : on migre l'ancienne entrée
                if spec is None and dev and dev in by_name:
                    old_ip = by_name[dev]
                    if old_ip in known and old_ip != b.host:
                        known[old_ip]["ip"] = b.host
                        known[b.host] = known.pop(old_ip)
                        for r in cfg.get("rooms", []):
                            r["bulbs"] = [b.host if h == old_ip else h for h in r.get("bulbs", [])]
                        migrated.append((name, old_ip, b.host))
                        spec = known[b.host]
                merged.append({"ip": b.host, "name": (spec or {}).get("name") or name})
            # avertissement si le même nom apparaît sur deux IP
            seen = {}
            for m in merged:
                nm = (m["name"] or "").strip().lower()
                if nm:
                    if nm in seen:
                        dup_warn.append((m["name"], seen[nm], m["ip"]))
                    else:
                        seen[nm] = m["ip"]
            for ip, spec in known.items():
                if ip not in {m["ip"] for m in merged}:
                    merged.append(spec)
            new_hosts = [b.host for b in found
                         if b.host not in orig_hosts and b.host not in {m[2] for m in migrated}]
            cfg["bulbs"] = merged
            save_config(cfg)
            for name, old_ip, new_ip in migrated:
                self._notify_q.put(("status", self._tr("migrated", n=name, old=old_ip, new=new_ip)))
            for name, ip1, ip2 in dup_warn:
                self._notify_q.put(("status", self._tr("dup_name", n=name, ips=f"{ip1}, {ip2}")))
            self._notify_q.put(("found", [b.host for b in found], new_hosts))
            for b in found:
                b.close()
        threading.Thread(target=work, daemon=True).start()

    # ---------- provisioning wizard (lampe reset, softAP) ----------

    def _prov_thread(self, fn):
        def work():
            self._notify_q.put(("prov_busy", True))
            try:
                fn()
            except Exception as e:
                self._notify_q.put(("prov_log", f"✗ {e}"))
                self._notify_q.put(("prov_done", False, str(e)))
            finally:
                self._notify_q.put(("prov_busy", False))
        threading.Thread(target=work, daemon=True).start()

    @Slot()
    def scanAps(self):
        import provision
        def work():
            try:
                aps = provision.scan_aps(log=lambda m: None)
                self._notify_q.put(("aps", aps))
            except Exception as e:
                self._notify_q.put(("prov_log", f"✗ {e}"))
        self._prov_thread(work)

    @Slot(str)
    def joinAp(self, ssid):
        import provision, miio, time as _t
        def work():
            try:
                self._prev_conn = provision.current_connection()   # WiFi à restaurer après
                self._notify_q.put(("prov_log", self._tr("prov_joining", ssid=ssid)))
                provision.join_ap(ssid)
                _t.sleep(1.5)
                self._setup_ip = miio.guess_setup_ip()
                self._notify_q.put(("prov_log", self._tr("prov_joined", ip=self._setup_ip)))
                self._notify_q.put(("prov_join_done", True, self._setup_ip))
                self._notify_q.put(("prov_ap_joined", self._setup_ip))
            except Exception as e:
                self._notify_q.put(("prov_log", f"✗ {e}"))
                self._notify_q.put(("prov_join_done", False, str(e)))
        self._prov_thread(work)

    @Slot(str, str)
    def runOnboard(self, ssid, psk):
        import provision, miio
        def work():
            ok = True
            try:
                ip = getattr(self, "_setup_ip", None) or miio.guess_setup_ip()
                self._notify_q.put(("prov_log", self._tr("prov_running", ip=ip)))
                provision.onboard(ip, ssid, psk, lan_control=True,
                                  log=lambda m: self._notify_q.put(("prov_log", m)))
            except Exception as e:
                ok = False
                self._notify_q.put(("prov_log", f"✗ {e}"))
            finally:
                # dans tous les cas : quitter l'AP de la lampe et revenir au WiFi normal
                prev = getattr(self, "_prev_conn", None)
                if prev:
                    try:
                        provision.reconnect(prev)
                        self._notify_q.put(("prov_log", self._tr("prov_reconnected", name=prev)))
                    except Exception as e:
                        self._notify_q.put(("prov_log", f"✗ reconnect: {e}"))
            self._notify_q.put(("prov_done", ok,
                                self._tr("prov_success" if ok else "prov_done_fail")))
            self.discover()   # succès ou échec → on re-scanne le réseau
        self._prov_thread(work)

    @Slot(str, str, bool, result=bool)
    def lanctl(self, ip, device_id, on):
        import provision
        try:
            token = provision.load_token(device_id)
            return provision.lan_control(ip, token, on, log=lambda m: None)
        except Exception as e:
            self._notify_q.put(("status", f"lanctl: {e}"))
            return False

    def _send(self, row, fn, msg, local, unsupported=None):
        """Envoi optimiste : `local(b)` met à jour l'UI tout de suite ; si la commande
        échoue côté lampe, on restaure les props d'avant (revert) et on refresh la row.
        Si l'erreur est 'method not supported' et `unsupported` est donné, la feature
        est marquée non supportée pour cette lampe (contrôle caché)."""
        rec, b = self._row_bulb(row)
        if not b:
            return
        old = dict(b.props)
        local(b)
        self.model.row_changed(row)
        def work():
            try:
                fn()
                if msg:
                    self._notify_q.put(("status", msg))
            except BulbError as e:
                b.props.clear()
                b.props.update(old)
                # Si la reconnexion a échoué, le socket n'est plus utilisable :
                # ne pas laisser la lampe artificiellement online dans le modèle.
                if not b.is_connected:
                    self._notify_q.put(("disconnected", b))
                if unsupported and "not supported" in str(e).lower():
                    self._unsupported.add((b.host, unsupported))
                self._notify_q.put(("refresh_row", row))
                self._notify_q.put(("status", str(e)))
        self._pool.submit(work)

    @Slot(int, bool)
    def setPower(self, row, on):
        rec, b = self._row_bulb(row)
        if not b:
            return
        self._send(row, lambda: b.power(on, "smooth", 400),
                   self._tr("power_on" if on else "power_off", name=rec["name"]),
                   lambda b: b.props.update({"power": "on" if on else "off"}))

    @Slot(int)
    def togglePower(self, row):
        rec, b = self._row_bulb(row)
        if not b:
            return
        new = "off" if b.props.get("power") == "on" else "on"
        self._send(row, lambda: b.toggle(), self._tr("toggle", name=rec["name"]),
                   lambda b: b.props.update({"power": new}))

    @Slot(int, int)
    def setBrightness(self, row, v):
        rec, b = self._row_bulb(row)
        if not b:
            return
        self._send(row, lambda: b.bright(v, "smooth", 300),
                   self._tr("bright_set", name=rec["name"], v=v),
                   lambda b: b.props.update({"bright": str(v)}))

    @Slot(int, str)
    def setColor(self, row, hexstr):
        rec, b = self._row_bulb(row)
        if not b:
            return
        try:
            val = int(hexstr.lstrip("#"), 16)
        except ValueError:
            return
        # mise à jour locale immédiate : la pastille (hex) suit tout de suite,
        # même si la notif de la lampe est incomplète ; revert si la commande échoue
        self._send(row, lambda: b.rgb(val, effect="smooth", duration=400),
                   self._tr("color_set", name=rec["name"], c=f"#{val:06X}"),
                   lambda b: b.props.update({"rgb": str(val), "color_mode": "2"}))

    @Slot(int, int)
    @Slot(int, int, int)
    def setCt(self, row, k, bright=None):
        """Change le CT, avec éventuellement la luminosité de la light card.

        Les appels à deux arguments (rooms, anciens harnais) gardent le comportement
        CT seul. La light card passe la valeur actuelle de son slider brightness en
        troisième argument, pour ne pas dépendre d'une propriété pas encore sync.
        """
        rec, b = self._row_bulb(row)
        if not b:
            return
        if bright is not None:
            bright = max(1, min(100, int(bright)))
        model = (b.props.get("model") or "")
        if model.startswith("strip"):
            # les strips n'ont pas de mode blanc/CT : on émule par une couleur RGB
            # (avec décalage +1000 K, sinon le strip paraît trop chaud vs les autres)
            r, g, bb = self._kelvin_to_rgb(k + self.STRIP_CT_OFFSET_K)
            val = (r << 16) | (g << 8) | bb
            ct_props = {"ct": str(k), "color_mode": "1", "rgb": str(val)}
            msg = self._tr("ct_emulated", name=rec["name"], k=k, c=f"{val:06X}")
            def send_ct():
                b.rgb(val, effect="smooth", duration=400)
        else:
            ct_props = {"ct": str(k), "color_mode": "1"}
            msg = self._tr("ct_set", name=rec["name"], k=k)
            def send_ct():
                b.ct(k, "smooth", 400)

        def fn():
            # Envoyer d'abord la luminosité demandée, puis le CT/RGB : les deux
            # valeurs du slider sont ainsi appliquées lors d'un changement de CT.
            if bright is not None:
                b.bright(bright, "smooth", 300)
            send_ct()

        def local(b):
            b.props.update(ct_props)
            if bright is not None:
                b.props.update({"bright": str(bright)})

        # mise à jour locale immédiate : le slider température ne revient pas en
        # arrière ; revert sur les anciennes valeurs si la commande échoue
        self._send(row, fn, msg, local)

    @Slot(int, bool)
    def setFlow(self, row, on):
        rec, b = self._row_bulb(row)
        if not b:
            return
        self._send(row, lambda: b.flow(FLOW_DISCO) if on else b.flow_stop(),
                   self._tr("flow_on" if on else "flow_off", name=rec["name"]),
                   lambda b: b.props.update({"flowing": "1" if on else "0"}),
                   unsupported="flow")

    @Slot(int, int)
    def setDelayoff(self, row, minutes):
        rec, b = self._row_bulb(row)
        if not b:
            return
        self._send(row, lambda: b.delayoff(minutes),
                   self._tr("delayoff_set", name=rec["name"], m=minutes),
                   lambda b: b.props.update({"delayoff": str(minutes)}),
                   unsupported="delayoff")

    @Slot()
    def allOn(self):
        for i in range(self.model.rowCount()):
            self.setPower(i, True)

    @Slot()
    def allOff(self):
        for i in range(self.model.rowCount()):
            self.setPower(i, False)

    @Slot(int)
    def allBrightness(self, v):
        for i in range(self.model.rowCount()):
            self.setBrightness(i, v)

    @Slot(str)
    def allColor(self, hexstr):
        for i in range(self.model.rowCount()):
            self.setColor(i, hexstr)

    # ---------- rename ----------

    @Slot(int, str)
    def renameBulb(self, row, name):
        name = (name or "").strip()
        rec = self.model.row(row)
        if rec is None or not name:
            return
        cfg = load_config()
        for b in cfg.get("bulbs", []):
            if b["ip"] == rec["host"]:
                b["name"] = name
        save_config(cfg)
        rec["name"] = name
        rec["snap"] = None
        self.model.row_changed(row)
        bulb = rec["bulb"]
        if bulb is not None:
            self._pool.submit(self._safe, lambda: bulb.set_name(name))
        self._notify_q.put(("status", self._tr("renamed", host=rec["host"], name=name)))

    # ---------- rooms ----------

    @Slot(result="QVariantList")
    def rooms(self):
        return [{"name": r.get("name", ""), "emoji": r.get("emoji", "🚪"),
                 "count": len(r.get("bulbs", [])), "bulbs": list(r.get("bulbs", []))}
                for r in load_config().get("rooms", [])]

    def _save_rooms(self, rooms):
        cfg = load_config()
        cfg["rooms"] = rooms
        save_config(cfg)

    def _room_hosts(self, name):
        for r in load_config().get("rooms", []):
            if r.get("name") == name:
                return list(r.get("bulbs", []))
        return []

    @Slot(str, str, "QVariantList")
    def createRoom(self, name, emoji, hosts):
        name = (name or "").strip()
        if not name:
            return
        cfg = load_config()
        rooms = cfg.setdefault("rooms", [])
        if any(r.get("name") == name for r in rooms):
            self._notify_q.put(("status", self._tr("room_exists", name=name)))
            return
        rooms.append({"name": name, "emoji": emoji or "🚪", "bulbs": [str(h) for h in hosts]})
        self._save_rooms(rooms)
        self._notify_q.put(("status", self._tr("room_created", name=name, n=len(hosts))))

    @Slot(str, str, str, "QVariantList")
    def updateRoom(self, oldName, name, emoji, hosts):
        name = (name or "").strip()
        if not name:
            return
        cfg = load_config()
        rooms = cfg.setdefault("rooms", [])
        for r in rooms:
            if r.get("name") == oldName:
                r["name"] = name
                r["emoji"] = emoji or "🚪"
                r["bulbs"] = [str(h) for h in hosts]
                break
        else:
            rooms.append({"name": name, "emoji": emoji or "🚪", "bulbs": [str(h) for h in hosts]})
        self._save_rooms(rooms)
        self._notify_q.put(("status", self._tr("room_updated", name=name)))

    @Slot(str)
    def deleteRoom(self, name):
        cfg = load_config()
        cfg["rooms"] = [r for r in cfg.get("rooms", []) if r.get("name") != name]
        self._save_rooms(cfg["rooms"])
        self._notify_q.put(("status", self._tr("room_deleted", name=name)))

    def _room_rows(self, name):
        rows = []
        for host in self._room_hosts(name):
            row = self.model.find_row(host)
            if row >= 0:
                rows.append(row)
        return rows

    # ---------- quick colors (persistées en config) ----------

    @Slot(result="QVariantList")
    def quickColors(self):
        return [str(c) for c in load_config().get("quick_colors", [])]

    @Slot(str)
    def addQuickColor(self, hexstr):
        cfg = load_config()
        qc = [str(c).upper() for c in cfg.get("quick_colors", [])]
        h = str(hexstr).upper()
        if h not in qc:
            qc.append(h)
        cfg["quick_colors"] = qc
        save_config(cfg)
        self._notify_q.put(("quickcolors", qc))

    @Slot()
    def removeLastQuickColor(self):
        cfg = load_config()
        qc = [str(c) for c in cfg.get("quick_colors", [])]
        if qc:
            qc.pop()
        cfg["quick_colors"] = qc
        save_config(cfg)
        self._notify_q.put(("quickcolors", qc))

    @Slot(str, bool)
    def roomSetPower(self, name, on):
        for row in self._room_rows(name):
            self.setPower(row, on)

    @Slot(str, int)
    def roomSetBrightness(self, name, v):
        for row in self._room_rows(name):
            self.setBrightness(row, v)

    @Slot(str, str)
    def roomSetColor(self, name, hexstr):
        for row in self._room_rows(name):
            self.setColor(row, hexstr)

    @Slot(str, int)
    def roomSetCt(self, name, k):
        for row in self._room_rows(name):
            self.setCt(row, k)

    @Slot(str, bool)
    def roomSetFlow(self, name, on):
        for row in self._room_rows(name):
            self.setFlow(row, on)


def wheel_png_path():
    """Pré-rendu de la roue HSV en PNG (une seule fois, mis en cache) — évite tout
    repaint Canvas coûteux dans le thread principal."""
    cache_dir = os.path.expanduser("~/.cache/yeelume")
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, "wheel.png")
    if os.path.exists(path):
        return path
    from PySide6.QtGui import QImage, QColor
    size = 256
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    c = size / 2
    R = size / 2
    hole = R * 0.26
    for y in range(size):
        for x in range(size):
            dx, dy = x - c, y - c
            d = math.hypot(dx, dy)
            if d > R or d < hole:
                continue
            h = (math.degrees(math.atan2(dy, dx)) + 360) % 360
            r, g, b = colorsys.hsv_to_rgb(h / 360.0, min(1.0, (d - hole) / (R - hole)), 1.0)
            img.setPixelColor(x, y, QColor.fromRgb(int(r * 255), int(g * 255), int(b * 255)))
    img.save(path)
    return path


def dark_palette():
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#12141a"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#e8e8e8"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#1a1d24"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#14171e"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#e8e8e8"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#2a2e37"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#e8e8e8"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#3d7bfd"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    return pal


def main():
    # App graphique : ne jamais être stoppée par le contrôle de jobs du terminal
    # (SIGTSTP = Ctrl+Z, SIGTTIN/SIGTTOU = I/O terminal en arrière-plan).
    for sig in (signal.SIGTSTP, signal.SIGTTIN, signal.SIGTTOU):
        try:
            signal.signal(sig, signal.SIG_IGN)
        except (ValueError, OSError):
            pass

    QQuickStyle.setStyle("Fusion")
    app = QGuiApplication(sys.argv)
    app.setApplicationName("yeelume")
    app.setOrganizationName("vanfossi")
    if os.path.exists(ICON_PNG):
        app.setWindowIcon(QIcon(ICON_PNG))
    app.setPalette(dark_palette())

    backend = Backend()   # aucun blocage réseau ici
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("wheelImage", "file://" + wheel_png_path())
    engine.rootContext().setContextProperty("appIcon", "file://" + os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.png"))
    qml_file = os.path.join(APP_DIR, "qml", "main.qml")
    engine.load(QUrl.fromLocalFile(qml_file))
    if not engine.rootObjects():
        print(f"ERREUR: impossible de charger {qml_file}", file=sys.stderr)
        return 1

    # scan auto en arrière-plan peu après l'ouverture (non bloquant)
    QTimer.singleShot(800, backend.discover)

    # heartbeat de debug : YEELIGHT_HB=1 → log toutes les 2s (détecte un freeze de la boucle Qt)
    if os.environ.get("YEELIGHT_HB"):
        def hb():
            print(f"[hb {time.strftime('%H:%M:%S')}] rows={backend.model.rowCount()}", flush=True)
        timer = QTimer()
        timer.setInterval(2000)
        timer.timeout.connect(hb)
        timer.start()

    if "--smoke-test" in sys.argv:
        def check():
            print("SMOKE: roots =", len(engine.rootObjects()),
                  "| rows =", backend.model.rowCount(), flush=True)
            for i in range(backend.model.rowCount()):
                print("SMOKE bulb", i, "=", backend.bulbInfo(i), flush=True)
            app.quit()
        QTimer.singleShot(6000, check)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
