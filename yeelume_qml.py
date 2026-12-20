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
    remontent via une queue.Queue consommée par des QTimer sur le thread principal
    (25 ms pour la queue, 250 ms pour les snapshots), seuls à émettre
    dataChanged / modelReset / statusMessage.
  - l'app ignore SIGTSTP/SIGTTIN/SIGTTOU (pas de freeze par job control terminal)
"""
import colorsys
import copy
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

from yeelume import (Bulb, BulbError, CommandSuperseded, discover, load_config,
                     save_config, SCENE_VERSION, STEP_DELAY_MIN_MS, STEP_DELAY_MAX_MS,
                     call_cancellation, call_background, new_id, normalize_scene,
                     reconcile_bulbs)

APP_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_PNG = os.path.expanduser("~/.local/share/icons/yeelume.png")
FLOW_DISCO = "800, 2, 5700, 100, 800, 2, 16711680, 100, 800, 2, 65280, 100, 800, 2, 255, 100"
CONNECT_TIMEOUT = 2.5
COMMAND_CONFIRM_TIMEOUT_S = 5.0
PROPS_REFRESH = ["power", "bright", "color_mode", "ct", "rgb", "hue", "sat", "name", "model", "fw_ver", "flowing", "flow_params", "delayoff"]
UI_TICK_MS = 250
SUPPORTED_EFFECTS = ("smooth", "sudden")

ROLES = ["name", "host", "online", "power", "bright", "hex", "ct", "hue", "sat", "colorMode", "model", "id"]
ROLE_KEYS = {Qt.UserRole + 1 + i: r.encode() for i, r in enumerate(ROLES)}

TRANSLATIONS = {
    "fr": {
        "search": "🔍 Rechercher", "all_on": "Tout ON", "all_off": "Tout OFF",
        "tab_bulbs": "💡 Lampes", "tab_rooms": "🚪 Rooms",
        "new_room": "＋ Nouvelle room",
        "scene_manager": "🎬 Scene manager", "new_scene": "＋ New scene",
        "no_scenes": "Aucune scene\nCrée-en une avec ＋",
        "scene_name_required": "Hé ! Il faut un nom pour la scene 🙂",
        "scene_target": "Cible", "scene_mode": "Mode", "scene_power": "Power",
        "scene_color": "Couleur", "mode_preset": "Preset",
        "mode_timed": "Timed", "mode_music": "Music",
        "scene_save": "Sauvegarder", "scene_apply": "Appliquer", "scene_stop": "Stop",
        "scene_active": "active", "scene_saved": "Scene « {name} » sauvegardée",
        "scene_applied": "Scene « {name} » appliquée", "scene_stopped": "Scene « {name} » arrêtée",
        "scene_no_target": "Aucune lampe joignable pour cette scene",
        "scene_no_steps": "Ajoute au moins une step",
        "scene_end": "Fin", "end_hold": "Hold (garder)", "end_repeat": "Repeat",
        "steps": "Steps", "step": "Step", "add_step": "＋ Step", "remove_step": "− Step",
        "step_delay": "Delay", "no_steps": "Aucune step\nClique sur ＋ pour en ajouter une",
        "soon": "bientôt", "seconds": "s",
        "offline": "hors ligne", "on": "ON", "off": "OFF", "rename": "Renommer", "model": "modèle",
        "edit": "✎ Modifier", "delete": "Supprimer",
        "room_on": "Room ON", "room_off": "Room OFF",
        "del_room_tip": "Supprimer la room", "del_room_title": "Supprimer la room « {n} » ?",
        "del_room_msg": "La room « {n} » sera supprimée (les lampes elles-mêmes ne sont pas touchées).",
        "room_name_required": "Hé ! Il faut un nom pour créer ou modifier une room 🙂",
        "ok": "OK", "cancel": "Annuler",
        "about": "À propos", "made_by": "par Valentin Anfossi",
        "mode_ct": "Mode température (CT)", "mode_rgb": "Mode couleur (RGB/HSV)",
        "color_mode": "Mode couleur",
        "flow_btn": "🌈 Flow", "auto_off": "Extinction auto", "minutes": "min",
        "delayoff_set": "{name} → extinction auto dans {m} min",
        "no_rooms": "Aucune room\nCrée-en une avec ＋", "bulbs_unit": "lampe(s)",
        "brightness": "Luminosité", "brightness_room": "Luminosité de la room",
        "temp": "Température", "temp_emulated": "(émulée)", "temp_room": "Température de la room",
        "quick_colors": "Couleurs rapides",
        "settings": "⚙️ Paramètres", "back": "💡 Retour", "general": "Général", "language": "Langue",
        "advanced": "Avancé", "effect": "Effet de transition", "duration": "Durée",
        "effect_smooth": "Smooth", "effect_sudden": "Sudden",
        "advanced_effect_hint": "Smooth interpole sur la durée ; Sudden est instantané et ignore la durée.",
        "diagnostic": "Diagnostic",
        "diagnostic_lamp": "Lampe",
        "diagnostic_command": "Commande preset",
        "diagnostic_method": "Méthode JSON-RPC",
        "diagnostic_params": "Params (tableau JSON)",
        "diagnostic_send": "▶ Tester",
        "diagnostic_clear": "Effacer les logs",
        "diagnostic_logs": "Échanges YeeLume ↔ lampe",
        "diagnostic_hint": "Commande réelle envoyée à la lampe. Modifie la méthode et les params JSON pour tester ce que tu veux.",
        "diagnostic_busy": "Test en cours…",
        "diagnostic_started": "Diagnostic démarré",
        "diagnostic_no_lamp": "Aucune lampe sélectionnable",
        "diagnostic_empty": "Les requêtes et réponses apparaîtront ici.",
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
        "scene_created": "Scene « {name} » créée", "scene_renamed": "Scene « {name} » renommée",
        "scene_exists": "La scene « {name} » existe déjà",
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
        "identity_conflict": "⚠️ Conflit d’identité pendant le scan : {details} — migration ignorée",
    },
    "en": {
        "search": "🔍 Search", "all_on": "All ON", "all_off": "All OFF",
        "tab_bulbs": "💡 Bulbs", "tab_rooms": "🚪 Rooms",
        "new_room": "＋ New room", "no_bulbs": "No bulb\nClick 🔄 Refresh",
        "scene_manager": "🎬 Scene manager", "new_scene": "＋ New scene",
        "no_scenes": "No scene\nCreate one with ＋",
        "scene_name_required": "Hey! A scene name is required 🙂",
        "scene_target": "Target", "scene_mode": "Mode", "scene_power": "Power",
        "scene_color": "Color", "mode_preset": "Preset",
        "mode_timed": "Timed", "mode_music": "Music",
        "scene_save": "Save", "scene_apply": "Apply", "scene_stop": "Stop",
        "scene_active": "active", "scene_saved": "Scene « {name} » saved",
        "scene_applied": "Scene « {name} » applied", "scene_stopped": "Scene « {name} » stopped",
        "scene_no_target": "No online light for this scene",
        "scene_no_steps": "Add at least one step",
        "scene_end": "End", "end_hold": "Hold", "end_repeat": "Repeat",
        "steps": "Steps", "step": "Step", "add_step": "＋ Step", "remove_step": "− Step",
        "step_delay": "Delay", "no_steps": "No steps\nClick ＋ to add one",
        "soon": "soon", "seconds": "s",
        "offline": "offline", "on": "ON", "off": "OFF", "rename": "Rename", "model": "model",
        "edit": "✎ Edit", "delete": "Delete",
        "room_on": "Room ON", "room_off": "Room OFF",
        "del_room_tip": "Delete room", "del_room_title": "Delete room « {n} »?",
        "del_room_msg": "Room « {n} » will be deleted (the lamps themselves are not touched).",
        "room_name_required": "Hey! A name is required to create or edit a room 🙂",
        "ok": "OK", "cancel": "Cancel",
        "about": "About", "made_by": "by Valentin Anfossi",
        "mode_ct": "Color temperature mode (CT)", "mode_rgb": "Color mode (RGB/HSV)",
        "color_mode": "Color mode",
        "flow_btn": "🌈 Flow", "auto_off": "Auto-off", "minutes": "min",
        "delayoff_set": "{name} → auto-off in {m} min",
        "no_rooms": "No room\nCreate one with ＋", "bulbs_unit": "bulb(s)",
        "brightness": "Brightness", "brightness_room": "Room brightness",
        "temp": "Temperature", "temp_emulated": "(emulated)", "temp_room": "Room temperature",
        "quick_colors": "Quick colors",
        "settings": "⚙️ Settings", "back": "💡 Back", "general": "General", "language": "Language",
        "advanced": "Advanced", "effect": "Transition effect", "duration": "Duration",
        "effect_smooth": "Smooth", "effect_sudden": "Sudden",
        "advanced_effect_hint": "Smooth interpolates over the duration; Sudden is instant and ignores duration.",
        "diagnostic": "Diagnostic",
        "diagnostic_lamp": "Lamp",
        "diagnostic_command": "Preset command",
        "diagnostic_method": "JSON-RPC method",
        "diagnostic_params": "Params (JSON array)",
        "diagnostic_send": "▶ Test",
        "diagnostic_clear": "Clear logs",
        "diagnostic_logs": "YeeLume ↔ lamp exchange",
        "diagnostic_hint": "Real command sent to the lamp. Edit the method and JSON params to test what you want.",
        "diagnostic_busy": "Test running…",
        "diagnostic_started": "Diagnostic started",
        "diagnostic_no_lamp": "No selectable lamp",
        "diagnostic_empty": "Requests and responses will appear here.",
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
        "scene_created": "Scene « {name} » created", "scene_renamed": "Scene « {name} » renamed",
        "scene_exists": "Scene « {name} » already exists",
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
        "identity_conflict": "⚠️ Identity conflict during scan: {details} — migration ignored",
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
        if k == "id":
            return rec.get("id") or rec["host"]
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
    scenesChanged = Signal()
    sceneRuntimeChanged = Signal()
    # provisioning wizard
    provAps = Signal("QVariantList")
    provLog = Signal(str)
    provDone = Signal(bool, str)
    provBusy = Signal(bool)
    provApJoined = Signal(str)          # ip estimée de la lampe en mode AP
    provJoinDone = Signal(bool, str)
    quickColorsChanged = Signal("QVariantList")
    # Diagnostic lampe : événements structurés consommés par le thread Qt.
    diagnosticLog = Signal("QVariantMap")
    diagnosticBusyChanged = Signal(bool)

    def __init__(self):
        super().__init__()
        self.model = BulbModel(self)
        self._pool = ThreadPoolExecutor(max_workers=8)
        self._notify_q = queue.Queue()   # items: ("status", msg) | ("ready", bulb) | ("found", [hosts])
        self._unsupported = set()   # (host, feature) refusées par le firmware
        self._supported = set()     # (host, feature) confirmées par une commande réelle
        self._rooms_snapshot = None
        self._scenes_snapshot = None
        self._scene_lock = threading.RLock()
        self._scene_owners = {}       # host -> scene id
        self._scene_tokens = {}       # host -> génération de la commande active
        self._scene_generation = 0
        self._manual_tokens = {}      # host -> dernière opération manuelle
        self._manual_generation = 0
        self._pending_commands = {}   # host -> clé anti-reclick + génération + deadline
        self._step_stops = {}     # host -> Event qui réveille le coordinateur Timed
        self._scene_flow_active = {}  # host -> flow natif à arrêter avant une commande manuelle
        self._scene_flow_locks = {}   # host -> lock stop/démarrage du flow natif
        self._scene_flow_serial = 0
        self._diagnostic_lock = threading.Lock()
        self._diagnostic_busy = False
        self._diagnostic_generation = 0
        self._load_from_config()
        # Timers UI : seuls endroits où l'on émet des signaux du modèle.
        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(UI_TICK_MS)
        self._ui_timer.timeout.connect(self._ui_tick)
        self._ui_timer.start()
        # Les steps Timed ont besoin d'une queue plus réactive que les snapshots
        # de config/props, sans augmenter la fréquence de ces derniers.
        self._notify_timer = QTimer(self)
        self._notify_timer.setInterval(25)
        self._notify_timer.timeout.connect(self._drain_notify_q)
        self._notify_timer.start()

    # ---------- config / connexion (threads) ----------

    def _load_from_config(self):
        cfg = load_config()
        rows = [{"host": s["ip"], "id": s.get("id") or s["ip"],
                 "yeelight_id": s.get("yeelight_id"),
                 "name": s.get("name") or s["ip"], "bulb": None, "snap": None}
                for s in cfg.get("bulbs", [])]
        self.model.set_rows(rows)
        for rec in rows:
            self._pool.submit(self._connect, rec["host"], rec["name"])

    def _connect(self, ip, name, yeelight_id=None):
        """Tourne dans le pool : ne bloque jamais le thread principal."""
        try:
            b = Bulb(ip, name=name, timeout=CONNECT_TIMEOUT, yeelight_id=yeelight_id)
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

    def _drain_notify_q(self):
        # File cross-thread consommée uniquement sur le thread principal.
        # Les deadlines sont vérifiées ici pour débloquer même si le worker
        # réseau est encore bloqué dans son socket.
        self._expire_pending_commands()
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
            elif kind == "scene_runtime":
                self.sceneRuntimeChanged.emit()
            elif kind == "scene_step":
                self._ui_scene_step(*item[1:])
            elif kind == "steps_finished":
                _, host, scene_id, generation = item
                # Une ancienne exécution ne doit jamais arrêter la scene qui
                # a remplacé entre-temps.
                if self._scene_command_current(host, scene_id, generation):
                    self._clear_scene_owner(host)
            elif kind == "found":
                self._apply_found(item)
            elif kind == "pending_changed":
                row = self.model.find_row(item[1])
                if row >= 0:
                    self.model.row_changed(row)
            elif kind == "refresh_row":
                self.model.row_changed(item[1])
            elif kind == "quickcolors":
                self.quickColorsChanged.emit(item[1])
            elif kind == "diagnostic_log":
                self.diagnosticLog.emit(item[1])
            elif kind == "diagnostic_busy":
                self.diagnosticBusyChanged.emit(item[1])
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

    def _ui_tick(self):
        self._drain_notify_q()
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
        # Les scenes suivent le même chemin que les rooms : les slots écrivent
        # la config, et seul ce tick du thread principal émet le signal QML.
        scenes_sig = json.dumps(load_config().get("scenes", []), sort_keys=True, ensure_ascii=False)
        if scenes_sig != self._scenes_snapshot:
            self._scenes_snapshot = scenes_sig
            self.scenesChanged.emit()

    def _set_support(self, b, feature, supported):
        """Enregistre un support réel et notifie le thread UI via la queue."""
        key = (b.host, feature)
        if supported:
            self._supported.add(key)
            self._unsupported.discard(key)
        else:
            self._unsupported.add(key)
            self._supported.discard(key)
        row = self.model.find_row(b.host)
        if row >= 0:
            self._notify_q.put(("refresh_row", row))

    def _probe_support(self, b):
        """Confirme set_delayoff avec un no-op, sans prendre la priorité sur l'user."""
        key = (b.host, "delayoff")
        if key in self._supported or key in self._unsupported:
            return
        if (b.props.get("delayoff") in (None, "") or
                _int_or(b.props.get("delayoff"), 0) != 0):
            return                    # ne jamais annuler un timer actif
        try:
            with call_background():
                b.delayoff(0)
        except CommandSuperseded:
            return                    # une commande user garde sa priorité
        except BulbError as e:
            if "not supported" in str(e).lower():
                self._set_support(b, "delayoff", False)
            return
        self._set_support(b, "delayoff", True)

    def _init_bulb(self, b, props=None):
        """Lecture initiale/refresh de fond ; la sonde reste tentée si la
        lecture est remplacée, sans jamais voler le créneau d'une commande user."""
        with call_background():
            try:
                b.get_props(PROPS_REFRESH if props is None else props)
            except CommandSuperseded:
                pass
            self._probe_support(b)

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
        self._discard_scene_flow(rec["host"])
        self._clear_scene_owner(rec["host"], schedule_flow_stop=False)
        self._invalidate_manual_command(rec["host"])
        self.model.row_changed(row)
        self.statusMessage.emit(self._tr("offline_msg", name=rec["name"], host=rec["host"]))

    def _attach_bulb(self, b):
        row = self.model.find_row(b.host)
        if row < 0 or not b.is_connected:
            return
        rec = self.model.row(row)
        rec["bulb"] = b
        rec["name"] = b.name
        rec["yeelight_id"] = getattr(b, "yeelight_id", None) or rec.get("yeelight_id")
        if not getattr(b, "yeelight_id", None):
            b.yeelight_id = rec.get("yeelight_id")
        rec["snap"] = None
        self._pool.submit(self._safe, lambda b=b: self._init_bulb(b))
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
            rows.append({"host": ip, "id": spec.get("id") or ip,
                         "yeelight_id": spec.get("yeelight_id"),
                         "name": spec.get("name") or ip, "bulb": b,
                         "snap": dict(b.props) if b is not None else None})
        self.model.set_rows(rows)
        for rec in rows:
            if rec["bulb"] is None:
                self._pool.submit(self._connect, rec["host"], rec["name"])
            else:
                self._pool.submit(self._safe, lambda b=rec["bulb"]: self._init_bulb(b))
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
        except CommandSuperseded:
            pass                   # remplacer une ancienne sonde n'est pas une erreur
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

    # ---------- état complet des commandes manuelles ----------

    @staticmethod
    def _is_unsupported_error(error):
        """Erreurs qui autorisent un fallback, jamais quota/timeout/réseau."""
        message = str(error).lower()
        return any(marker in message for marker in (
            "not supported", "unknown method", "method not found",
            "invalid params", "invalid parameters"))

    @staticmethod
    def _is_cancellation_error(error):
        message = str(error).lower()
        return any(marker in message for marker in (
            "commande annulée", "cancelled", "canceled"))

    @staticmethod
    def _rgb_value(value, default=0xFFFFFF):
        try:
            if isinstance(value, str):
                text = value.strip()
                # Les props Yeelight sont des chaînes décimales ("16711680"),
                # tandis que les saisies UI utilisent #RRGGBB ou 0xRRGGBB.
                prefixed = text.startswith("#") or text.lower().startswith("0x")
                text = text.lstrip("#")
                if text.lower().startswith("0x"):
                    text = text[2:]
                return int(text, 16 if prefixed else 10) & 0xFFFFFF
            return int(value) & 0xFFFFFF
        except (TypeError, ValueError):
            return default

    def _make_light_state(self, b, on=None, brightness=None, mode=None,
                          ct=None, rgb=None):
        """Construit un état complet sans écraser l'autre mode couleur.

        Les props de la lampe conservent normalement le dernier RGB et le dernier
        CT. Cela permet au toggle QML de changer de mode sans transformer la
        couleur RGB en blanc calculé depuis le CT.
        """
        p = b.props
        if isinstance(on, str):
            on = on.lower() == "on"
        if on is None:
            on = p.get("power") == "on"
        try:
            brightness = int(_int_or(brightness, _int_or(p.get("bright"), 100)))
        except (TypeError, ValueError):
            brightness = 100
        brightness = max(1, min(100, brightness))
        if mode not in ("ct", "rgb"):
            mode = "ct" if _int_or(p.get("color_mode"), 2) == 1 else "rgb"
        ct = max(1700, min(6500, _int_or(ct, _int_or(p.get("ct"), 4000))))
        rgb = self._rgb_value(p.get("rgb") if rgb is None else rgb)
        return {"on": bool(on), "brightness": brightness, "mode": mode,
                "ct": ct, "rgb": rgb}

    def _light_flow_values(self, b, state):
        """Retourne (mode flow, valeur flow, RGB à stocker localement)."""
        if state["mode"] == "ct":
            if str(b.props.get("model") or "").startswith("strip"):
                r, g, bb = self._kelvin_to_rgb(state["ct"] + self.STRIP_CT_OFFSET_K)
                value = (r << 16) | (g << 8) | bb
                return 1, value, value       # les strips émulent le CT en RGB
            return 2, state["ct"], state["rgb"]
        return 1, state["rgb"], state["rgb"]

    def _update_light_props(self, b, state):
        """Applique de manière optimiste tout l'état affiché, pas seulement le slider."""
        _, _, rgb_value = self._light_flow_values(b, state)
        b.props.update({"power": "on" if state["on"] else "off",
                        "bright": str(state["brightness"])})
        if state["mode"] == "ct":
            b.props.update({"ct": str(state["ct"]), "color_mode": "1"})
            if str(b.props.get("model") or "").startswith("strip"):
                b.props.update({"rgb": str(rgb_value)})
        else:
            b.props.update({"rgb": str(state["rgb"]), "color_mode": "2"})

    def _legacy_light_state(self, b, state, effect, duration, current=None):
        """Fallback full-state pour les firmwares sans flow ou pour le OFF.

        set_scene cf allume une lampe OFF : on ne l'utilise donc pas pour un état
        OFF. La séquence conserve l'ordre historique (couleur/luminosité puis
        extinction) pour éviter un flash d'allumage.
        """
        def allowed():
            return current is None or bool(current())

        flow_mode, flow_value, _ = self._light_flow_values(b, state)

        def color():
            if not allowed():
                return
            if state["mode"] == "ct" and flow_mode == 2:
                b.ct(flow_value, effect, duration)
            else:
                b.rgb(flow_value, effect=effect, duration=duration)

        if state["on"]:
            if allowed():
                b.power(True, effect, duration)
            if allowed():
                b.bright(state["brightness"], effect, duration)
            color()
        else:
            if allowed():
                b.bright(state["brightness"], effect, duration)
            color()
            if allowed():
                b.power(False, effect, duration)
        return allowed()

    def _flow_with_fallback(self, b, state, expression, action, was_on,
                            effect, duration, current=None, count=1):
        """Exécute set_scene cf, puis start_cf sur refus de méthode/params.

        Retourne ``scene_flow``, ``start_flow`` ou ``legacy``. Les erreurs
        quota/timeout/annulation sont propagées : elles ne doivent jamais
        déclencher une seconde rafale de commandes. ``start_cf`` exige une lampe
        ON ; pour un ON depuis OFF, le fallback allume d'abord explicitement la
        lampe avant de démarrer le flow.
        """
        host = b.host
        if action == 2 and not was_on:
            return "legacy"       # ne jamais allumer puis éteindre une lampe OFF
        scene_allowed = (host, "scene_flow") not in self._unsupported
        start_allowed = (host, "start_flow") not in self._unsupported
        if not scene_allowed and not start_allowed:
            return "legacy"

        def check_current():
            if current is not None and not current():
                raise CommandSuperseded()

        if scene_allowed:
            check_current()
            try:
                b.scene_flow(expression, count=count, action=action)
                return "scene_flow"
            except CommandSuperseded:
                raise
            except BulbError as e:
                if not self._is_unsupported_error(e):
                    raise
                self._set_support(b, "scene_flow", False)

        if not start_allowed:
            return "legacy"
        check_current()
        if action in (0, 1) and not was_on:
            # Cette requête est uniquement nécessaire dans le fallback : start_cf
            # ne peut pas démarrer sur une lampe éteinte.
            b.power(True, effect, duration)
        check_current()
        try:
            b.start_flow(expression, count=count, action=action)
            return "start_flow"
        except CommandSuperseded:
            raise
        except BulbError as e:
            if not self._is_unsupported_error(e):
                raise
            self._set_support(b, "start_flow", False)
            return "legacy"

    def _manual_light_command(self, b, state, was_on, effect, duration, current=None):
        """Envoie l'état complet affiché par la light card."""
        flow_mode, flow_value, _ = self._light_flow_values(b, state)

        def stop_manual_flow(expected_serial=None):
            self._stop_scene_flow_if_needed(
                b, expected_serial=expected_serial, current=current,
                sources=("manual",))

        def legacy():
            # set_power/set_bright/set_rgb ne remplacent pas un flow en cours.
            stop_manual_flow()
            return self._legacy_light_state(b, state, effect, duration, current)

        if state["on"] and effect == "sudden":
            # set_scene color/CT ne remplace pas non plus un ancien flow :
            # arrêter le flow manuel avant cette commande directe.
            stop_manual_flow()
            if (b.host, "scene_color") not in self._unsupported:
                try:
                    b.scene_color(flow_value, state["brightness"],
                                  mode="ct" if flow_mode == 2 else "rgb")
                    return current is None or bool(current())
                except CommandSuperseded:
                    raise
                except BulbError as e:
                    if not self._is_unsupported_error(e):
                        raise
                    self._set_support(b, "scene_color", False)
            return self._legacy_light_state(b, state, effect, duration, current)

        if not state["on"] and (effect == "sudden" or not was_on):
            return legacy()

        flow_duration = max(50, int(duration))
        expression = f"{flow_duration}, {flow_mode}, {flow_value}, {state['brightness']}"
        # Le serial suit le flow pendant le limiteur/ACK ; Bulb.call prend le
        # flow_lock uniquement autour du sendall et revérifie current() sous
        # verrou, sans bloquer une commande plus récente pendant ces attentes.
        serial = self._mark_scene_flow_active(b, None, flow_duration,
                                              source="manual")
        try:
            method = self._flow_with_fallback(
                b, state, expression, 1 if state["on"] else 2, was_on,
                effect, duration, current=current)
            if method == "legacy":
                previous = self._restore_previous_scene_flow(b, serial)
                if previous is not None:
                    self._stop_scene_flow_if_needed(
                        b, expected_serial=previous["serial"], current=current)
            else:
                self._set_scene_flow_expiry(b, serial, flow_duration)
        except CommandSuperseded:
            self._restore_previous_scene_flow(b, serial)
            raise
        except BulbError as e:
            if self._is_cancellation_error(e):
                self._restore_previous_scene_flow(b, serial)
            else:
                # Timeout/quota : le flow a pu partir, conserver une échéance
                # conservative pour qu'une commande suivante puisse l'arrêter.
                self._set_scene_flow_expiry(b, serial, flow_duration)
            raise
        except Exception:
            self._set_scene_flow_expiry(b, serial, flow_duration)
            raise

        if method == "legacy":
            return self._legacy_light_state(b, state, effect, duration, current)
        return current is None or bool(current())

    def _send_light_state(self, row, overrides, msg, reclick_key=None):
        rec, b = self._row_bulb(row)
        if not b:
            return False
        state = self._make_light_state(b, **overrides)
        was_on = b.props.get("power") == "on"   # avant la mise à jour optimiste
        effect = self._effect_setting()
        duration = self._duration_setting()

        def fn(current):
            self._manual_light_command(b, state, was_on, effect, duration,
                                       current=current)

        def local(bulb):
            self._update_light_props(bulb, state)

        return self._send(row, fn, msg, local, reclick_key=reclick_key,
                          with_current=True, flow_sources=("scene",))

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

    @Property("QVariantList", notify=scenesChanged)
    def scenesList(self):
        return self.scenes()

    @Property("QVariantList", notify=sceneRuntimeChanged)
    def activeSceneIds(self):
        with self._scene_lock:
            return sorted(set(self._scene_owners.values()))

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

    settingsChanged = Signal()

    def _effect_setting(self):
        value = load_config().get("effect", "smooth")
        return value if value in SUPPORTED_EFFECTS else "smooth"

    def _duration_setting(self):
        return max(100, min(1000, _int_or(load_config().get("duration"), 400)))

    @Property(str, notify=settingsChanged)
    def effect(self):
        return self._effect_setting()

    @Property(int, notify=settingsChanged)
    def duration(self):
        return self._duration_setting()

    @Slot(str)
    def setEffect(self, effect):
        effect = str(effect or "").lower()
        if effect not in SUPPORTED_EFFECTS:
            return
        cfg = load_config()
        cfg["effect"] = effect
        save_config(cfg)
        self.settingsChanged.emit()

    @Slot(int)
    def setDuration(self, duration):
        duration = max(100, min(1000, _int_or(duration, 400)))
        cfg = load_config()
        cfg["duration"] = duration
        save_config(cfg)
        self.settingsChanged.emit()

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
            "id": rec.get("id") or rec["host"],
            "yeelightId": rec.get("yeelight_id") or getattr(b, "yeelight_id", None),
            "online": b is not None,
            "pending": self._pending_command_active(rec["host"]),
            "power": p.get("power") == "on",
            "bright": _int_or(p.get("bright"), 100),
            "hex": display_hex(p),
            # RGB brut distinct du hex d'affichage : en mode CT, hex est le
            # blanc calculé et ne doit pas remplacer la dernière couleur choisie.
            "rgbHex": f"#{self._rgb_value(p.get('rgb')):06X}",
            "ct": _int_or(p.get("ct"), 4000),
            "hue": _int_or(p.get("hue"), 0),
            "sat": _int_or(p.get("sat"), 100),
            "colorMode": _int_or(p.get("color_mode"), 0),
            "model": p.get("model", ""),
            "flowing": _int_or(p.get("flowing"), 0),
            "delayoff": _int_or(p.get("delayoff"), 0),
            "supportsFlow": p.get("flowing") not in (None, "") and (rec["host"], "flow") not in self._unsupported,
            "supportsDelayoff": (rec["host"], "delayoff") in self._supported,
        }

    @Slot()
    def refresh(self):
        # refresh resynchronise le on/off + les flags de support (flow/delayoff) :
        # la couleur/temp/luminosité restent celles choisies par l'user
        for rec in self.model._rows:
            if rec["bulb"] is not None:
                def work(b=rec["bulb"]):
                    self._init_bulb(b, ["power", "flowing", "delayoff"])
                self._pool.submit(self._safe, work)

    @Slot()
    def discover(self):
        self.scanStarted.emit()
        self.statusMessage.emit(self._tr("scan"))
        def work():
            cfg = load_config()
            found = discover(cfg.get("subnets", "auto"))
            result = reconcile_bulbs(cfg, found)
            save_config(cfg)
            for name, old_ip, new_ip in result["migrated"]:
                self._notify_q.put(("status", self._tr("migrated", n=name, old=old_ip, new=new_ip)))
            for name, ip1, ip2 in result["dup_warn"]:
                self._notify_q.put(("status", self._tr("dup_name", n=name, ips=f"{ip1}, {ip2}")))
            for conflict in result["conflicts"]:
                self._notify_q.put(("status", self._tr(
                    "identity_conflict", details=conflict.get("detail", str(conflict)))))
            self._notify_q.put(("found", result["found_hosts"], result["new_hosts"]))
            for b in found:
                b.close()
        threading.Thread(target=work, daemon=True).start()

    # ---------- diagnostic lampes ----------
    def _diagnostic_post(self, event):
        item = dict(event)
        item.setdefault("timestamp", time.time())
        self._notify_q.put(("diagnostic_log", item))

    def _diagnostic_current(self, generation):
        with self._diagnostic_lock:
            return (self._diagnostic_busy and
                    self._diagnostic_generation == generation)

    def _diagnostic_emit(self, generation, event):
        # Le lock couvre aussi le put pour qu'un événement tardif ne puisse pas
        # passer après le done de ce diagnostic.
        with self._diagnostic_lock:
            if not (self._diagnostic_busy and
                    self._diagnostic_generation == generation):
                return
            item = dict(event)
            item["diagnostic_id"] = generation
            item.setdefault("timestamp", time.time())
            self._notify_q.put(("diagnostic_log", item))

    def _diagnostic_finish(self, generation, method, ok, error=None):
        with self._diagnostic_lock:
            if generation != self._diagnostic_generation:
                return
            self._diagnostic_busy = False
            self._diagnostic_generation += 1  # invalide les traces tardives
            self._notify_q.put(("diagnostic_busy", False))
            event = {"direction": "done", "method": method,
                     "ok": bool(ok), "diagnostic_id": generation}
            if error:
                event["error"] = error
            event["timestamp"] = time.time()
            self._notify_q.put(("diagnostic_log", event))

    @Slot(int, str, "QVariantList", result=bool)
    def runDiagnostic(self, row, method, params):
        """Exécute une requête JSON-RPC brute et trace ses échanges.

        La méthode et les params sont volontairement libres pour diagnostiquer
        les firmwares. L'appelant confirme par le bouton Test que la commande
        réelle peut modifier la lampe.
        """
        method = str(method or "").strip()
        if not method or len(method) > 128 or "\r" in method or "\n" in method:
            self._diagnostic_post({"direction": "error", "method": method,
                                   "error": "Méthode JSON-RPC invalide"})
            return False
        if not isinstance(params, (list, tuple)):
            self._diagnostic_post({"direction": "error", "method": method,
                                   "error": "Les params doivent être un tableau JSON"})
            return False
        params = list(params)
        try:
            encoded = json.dumps(params, ensure_ascii=False, allow_nan=False)
            if len(encoded) > 65536:
                raise ValueError("Params trop volumineux")
        except (TypeError, ValueError) as e:
            self._diagnostic_post({"direction": "error", "method": method,
                                   "error": f"Params JSON invalides: {e}"})
            return False

        rec = self.model.row(row)
        b = rec.get("bulb") if rec is not None else None
        if rec is None or b is None or not getattr(b, "is_connected", False):
            self._diagnostic_post({"direction": "error", "method": method,
                                   "host": rec.get("host") if rec else "",
                                   "error": "Lampe hors ligne ou inconnue"})
            return False

        with self._diagnostic_lock:
            if self._diagnostic_busy:
                busy = True
            else:
                busy = False
                self._diagnostic_generation += 1
                generation = self._diagnostic_generation
                self._diagnostic_busy = True
                self._notify_q.put(("diagnostic_busy", True))
        if busy:
            self._diagnostic_post({"direction": "error", "method": method,
                                   "error": "Un diagnostic est déjà en cours"})
            return False

        host = rec["host"]
        try:
            # Le test est une action manuelle prioritaire : il ne doit pas être
            # écrasé par une scene ou par un flow natif encore actif.
            self._stop_scene_for_row(row)
            self._invalidate_manual_command(host)
            manual_generation = self._begin_manual_command(host)
            ssdp = getattr(b, "ssdp", None)
            ssdp = ssdp if isinstance(ssdp, dict) else {}
            self._diagnostic_emit(generation, {
                "direction": "local", "host": host, "method": method,
                "params": params, "message": self._tr("diagnostic_started"),
                "capabilities": {
                    "model": b.props.get("model"),
                    "fw_ver": b.props.get("fw_ver"),
                    "support": ssdp.get("support") or b.props.get("support"),
                },
            })
            self._pool.submit(self._run_diagnostic, b, host, manual_generation,
                              generation, method, params)
        except Exception as e:
            self._diagnostic_finish(generation, method, False, str(e))
            return False
        return True

    def _run_diagnostic(self, b, host, manual_generation, generation, method, params):
        ok = False
        error = None
        trace_state = {"error": False}

        def current():
            return (self._diagnostic_current(generation) and
                    self._manual_command_current(host, manual_generation))

        def trace(event):
            if event.get("direction") == "error":
                trace_state["error"] = True
            self._diagnostic_emit(generation, event)

        try:
            with self._flow_lock(host):
                self._stop_scene_flow_if_needed(b, current=current)
                if current():
                    with call_cancellation(current, self._flow_lock(host)):
                        b.call(method, params, trace=trace)
            ok = current()
            if not ok and error is None:
                error = "Commande annulée ou remplacée"
        except Exception as e:
            error = str(e)
            if not trace_state["error"]:
                self._diagnostic_emit(generation, {
                    "direction": "error", "host": host, "method": method,
                    "error": error,
                })
        finally:
            self._diagnostic_finish(generation, method, ok, error)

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

    def _send(self, row, fn, msg, local, unsupported=None,
              source="manual", scene_id=None, generation=None, on_done=None,
              reclick_key=None, with_current=False, flow_sources=None):
        """Envoi optimiste, avec arbitrage et anti-reclick ciblé.

        Une commande manuelle portant ``reclick_key`` refuse seulement les
        répétitions de cette même clé jusqu'à son accusé, son erreur ou le
        timeout. Les autres contrôles conservent l'arbitrage manuel existant.
        Les scenes portent leur propre token : un ancien worker ne peut plus
        écraser une valeur après Stop, changement manuel ou nouvel Apply.
        `on_done` est utilisé par le coordinateur Timed ; il ne doit jamais
        émettre de signal Qt. Avec `with_current`, `fn(current)` reçoit le token
        d'arbitrage pour vérifier aussi les fallbacks entre deux requêtes.
        `flow_sources` limite le stop préalable aux flows de ces sources ; les
        commandes natives manuelles remplacent leur propre flow sans stop inutile.
        """
        rec, b = self._row_bulb(row)
        host = rec["host"] if rec is not None else None
        manual_generation = None

        def done(ok):
            if (source == "manual" and host is not None
                    and manual_generation is not None):
                self._clear_pending_command(host, manual_generation)
            if on_done is not None:
                try:
                    on_done(ok)
                except Exception:
                    pass

        if not b:
            done(False)
            return False
        if source == "manual":
            manual_generation = self._try_begin_manual_command(host, reclick_key)
            if manual_generation is None:
                # Le clic est refusé : resynchronise le contrôle QML sur la
                # valeur optimiste de la commande déjà en cours.
                self.model.row_changed(row)
                done(False)
                return False
            self._stop_scene_for_row(row)
        if source == "scene" and not self._scene_command_current(host, scene_id, generation):
            done(False)
            return False
        old = dict(b.props)
        try:
            local(b)
        except Exception:
            done(False)
            raise
        # Cette émission montre aussi le nouvel état pending dans bulbInfo().
        self.model.row_changed(row)

        def current():
            if source == "scene":
                return self._scene_command_current(host, scene_id, generation)
            return self._manual_command_current(host, manual_generation)

        def work():
            ok = False
            try:
                if not current():
                    return
                with call_cancellation(current, self._flow_lock(host)):
                    # Si une transition native de scene est encore active, elle
                    # doit être arrêtée avant la nouvelle commande dans ce worker.
                    self._stop_scene_flow_if_needed(b, current=current,
                                                    sources=flow_sources)
                    if not current():
                        return
                    if with_current:
                        fn(current)
                    else:
                        fn()
                ok = current()
                if ok and msg:
                    self._notify_q.put(("status", msg))
            except CommandSuperseded:
                return               # la nouvelle valeur optimiste reste en place
            except BulbError as e:
                if not current():
                    return
                b.props.clear()
                b.props.update(old)
                # Si la reconnexion a échoué, le socket n'est plus utilisable :
                # ne pas laisser la lampe artificiellement online dans le modèle.
                if not b.is_connected:
                    self._notify_q.put(("disconnected", b))
                if unsupported and "not supported" in str(e).lower():
                    key = (b.host, unsupported)
                    self._unsupported.add(key)
                    self._supported.discard(key)
                self._notify_q.put(("refresh_row", row))
                self._notify_q.put(("status", str(e)))
            finally:
                done(ok)
        try:
            self._pool.submit(work)
        except Exception:
            done(False)
            raise
        return True

    @Slot(int, bool)
    def setPower(self, row, on):
        rec, b = self._row_bulb(row)
        if not b:
            return False
        return self._send_light_state(
            row, {"on": bool(on)},
            self._tr("power_on" if on else "power_off", name=rec["name"]),
            reclick_key="power")

    @Slot(int)
    def togglePower(self, row):
        rec, b = self._row_bulb(row)
        if not b:
            return False
        new_on = b.props.get("power") != "on"
        return self._send_light_state(
            row, {"on": new_on}, self._tr("toggle", name=rec["name"]),
            reclick_key="power")

    @Slot(int, int)
    def setBrightness(self, row, v):
        rec, b = self._row_bulb(row)
        if not b:
            return False
        return self._send_light_state(
            row, {"brightness": v},
            self._tr("bright_set", name=rec["name"], v=v))

    @Slot(int, str)
    def setColor(self, row, hexstr):
        rec, b = self._row_bulb(row)
        if not b:
            return False
        try:
            val = int(hexstr.lstrip("#"), 16) & 0xFFFFFF
        except (TypeError, ValueError):
            return False
        # La couleur choisie devient le mode actif ; le CT reste mémorisé pour
        # un prochain toggle sans perdre cette valeur RGB.
        return self._send_light_state(
            row, {"mode": "rgb", "rgb": val},
            self._tr("color_set", name=rec["name"], c=f"#{val:06X}"))

    @Slot(int, int)
    @Slot(int, int, int)
    def setCt(self, row, k, bright=None):
        """Change le CT en envoyant aussi power et brightness affichés."""
        rec, b = self._row_bulb(row)
        if not b:
            return False
        overrides = {"mode": "ct", "ct": k}
        if bright is not None:
            overrides["brightness"] = bright
        model = (b.props.get("model") or "")
        if model.startswith("strip"):
            r, g, bb = self._kelvin_to_rgb(
                max(1700, min(6500, int(k))) + self.STRIP_CT_OFFSET_K)
            val = (r << 16) | (g << 8) | bb
            msg = self._tr("ct_emulated", name=rec["name"], k=k, c=f"{val:06X}")
        else:
            msg = self._tr("ct_set", name=rec["name"], k=k)
        return self._send_light_state(row, overrides, msg)

    @Slot(int, bool, int, str, int, result=bool)
    @Slot(int, bool, int, str, int, bool, result=bool)
    def setLightState(self, row, on, brightness, mode, value, power_change=False):
        """Slot unique de la light card : envoyer tout ce que l'UI affiche.

        ``value`` est le Kelvin en mode ``ct`` et le RGB 0xRRGGBB en mode
        ``rgb``. Les anciens slots ci-dessus restent utilisables par les rooms,
        les boutons globaux et les harnais, et passent par le même sender.
        ``power_change`` conserve l'anti-reclick du switch ON/OFF de la card.
        """
        rec, b = self._row_bulb(row)
        if not b or mode not in ("ct", "rgb"):
            return False
        overrides = {"on": bool(on), "brightness": brightness, "mode": mode}
        if mode == "ct":
            overrides["ct"] = value
            if str(b.props.get("model") or "").startswith("strip"):
                k = max(1700, min(6500, int(value)))
                r, g, bb = self._kelvin_to_rgb(k + self.STRIP_CT_OFFSET_K)
                val = (r << 16) | (g << 8) | bb
                msg = self._tr("ct_emulated", name=rec["name"], k=k,
                               c=f"{val:06X}")
            else:
                msg = self._tr("ct_set", name=rec["name"], k=value)
        else:
            overrides["rgb"] = value
            msg = self._tr("color_set", name=rec["name"],
                           c=f"#{value & 0xFFFFFF:06X}")
        if power_change:
            msg = self._tr("power_on" if on else "power_off", name=rec["name"])
        return self._send_light_state(
            row, overrides, msg,
            reclick_key="power" if power_change else None)

    @Slot(int, bool)
    def setFlow(self, row, on):
        rec, b = self._row_bulb(row)
        if not b:
            return False
        was_on = b.props.get("power") == "on"
        effect = self._effect_setting()
        duration = self._duration_setting()

        def fn(current):
            if not on:
                if current is not None and not current():
                    return
                with self._scene_lock:
                    tracked = self._scene_flow_active.get(b.host) is not None
                if tracked:
                    self._stop_scene_flow_if_needed(b, current=current)
                else:
                    # Après un redémarrage de l'app, le flow peut être actif
                    # sur la lampe sans être dans le tracker local.
                    b.flow_stop()
                return

            # Flow est une commande spéciale continue : son expression disco
            # remplace les valeurs couleur/luminosité de la card et le flow
            # précédent sans coût de stop_cf supplémentaire.
            serial = self._mark_scene_flow_active(b, None, 0,
                                                  source="manual")
            try:
                method = self._flow_with_fallback(
                    b, {}, FLOW_DISCO, 0, was_on, effect, duration,
                    current=current, count=0)
                if method != "legacy":
                    self._set_scene_flow_continuous(b, serial)
            except CommandSuperseded:
                self._restore_previous_scene_flow(b, serial)
                raise
            except BulbError as e:
                if self._is_cancellation_error(e):
                    self._restore_previous_scene_flow(b, serial)
                else:
                    self._set_scene_flow_continuous(b, serial)
                raise
            except Exception:
                self._set_scene_flow_continuous(b, serial)
                raise
            if method == "legacy":
                self._restore_previous_scene_flow(b, serial)
                raise BulbError(f"{b.host}: flow -> method not supported")

        def local(bulb):
            bulb.props.update({"flowing": "1" if on else "0"})
            if on:
                bulb.props.update({"power": "on"})

        return self._send(row, fn,
                          self._tr("flow_on" if on else "flow_off", name=rec["name"]),
                          local, unsupported="flow", with_current=True,
                          flow_sources=())

    @Slot(int, int)
    def setDelayoff(self, row, minutes):
        rec, b = self._row_bulb(row)
        if not b:
            return
        def fn():
            b.delayoff(minutes)
            self._set_support(b, "delayoff", True)
        self._send(row, fn,
                   self._tr("delayoff_set", name=rec["name"], m=minutes),
                   lambda b: b.props.update({"delayoff": str(minutes)}),
                   unsupported="delayoff", flow_sources=())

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
        bulbs = cfg.get("bulbs", [])
        candidates = [b for b in bulbs
                      if (rec.get("id") and b.get("id") == rec.get("id"))
                      or (rec.get("yeelight_id") and
                          b.get("yeelight_id") == rec.get("yeelight_id"))]
        if not candidates:       # anciennes entrées sans ID local/matériel
            candidates = [b for b in bulbs if b.get("ip") == rec["host"]]
        for b in candidates:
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
        return [{"id": r.get("id") or f"room:{r.get('name', '')}",
                 "name": r.get("name", ""), "emoji": r.get("emoji", "🚪"),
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
        rooms.append({"id": new_id("room"), "name": name, "emoji": emoji or "🚪",
                      "bulbs": [str(h) for h in hosts]})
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
            rooms.append({"id": new_id("room"), "name": name, "emoji": emoji or "🚪",
                          "bulbs": [str(h) for h in hosts]})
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

    # ---------- scenes ----------

    @Slot(result="QVariantList")
    def scenes(self):
        # Copie les dictionnaires pour laisser le champ libre à de futures actions.
        return [dict(s) for s in load_config().get("scenes", [])]

    def _save_scenes(self, scenes):
        cfg = load_config()
        cfg["scenes"] = scenes
        save_config(cfg)

    @Slot(result=int)
    def createScene(self):
        cfg = load_config()
        scenes = cfg.setdefault("scenes", [])
        base = "New scene"
        existing = {str(s.get("name", "")).casefold() for s in scenes}
        name = base
        suffix = 2
        while name.casefold() in existing:
            name = f"{base} {suffix}"
            suffix += 1
        scenes.append({"id": new_id("scene"), "name": name,
                       "version": SCENE_VERSION, "mode": "preset"})
        self._save_scenes(scenes)
        self._notify_q.put(("status", self._tr("scene_created", name=name)))
        return len(scenes) - 1

    @Slot(result=str)
    def newStepId(self):
        return new_id("step")

    @Slot(int, str, result=bool)
    def renameScene(self, index, name):
        name = (name or "").strip()
        cfg = load_config()
        scenes = cfg.get("scenes", [])
        if not name or index < 0 or index >= len(scenes):
            return False
        folded = name.casefold()
        if any(i != index and str(s.get("name", "")).casefold() == folded
               for i, s in enumerate(scenes)):
            self._notify_q.put(("status", self._tr("scene_exists", name=name)))
            return False
        scenes[index]["name"] = name
        self._save_scenes(scenes)
        self._notify_q.put(("status", self._tr("scene_renamed", name=name)))
        return True

    @Slot(str, "QVariantMap", result=bool)
    def updateScene(self, scene_id, data):
        """Sauvegarde le draft QML sans laisser modifier l'identité de la scene."""
        cfg = load_config()
        scenes = cfg.get("scenes", [])
        for i, existing in enumerate(scenes):
            if existing.get("id") != scene_id:
                continue
            merged = dict(existing)
            merged.update(dict(data))
            name = str(merged.get("name") or "").strip()
            if not name:
                self._notify_q.put(("status", self._tr("scene_name_required")))
                return False
            folded = name.casefold()
            if any(other.get("id") != scene_id and
                   str(other.get("name", "")).casefold() == folded for other in scenes):
                self._notify_q.put(("status", self._tr("scene_exists", name=name)))
                return False
            merged["name"] = name
            merged["id"] = existing["id"]
            merged["version"] = existing.get("version", SCENE_VERSION)
            requested_mode = str(merged.get("mode") or existing.get("mode") or "preset")
            if requested_mode == "simple":
                requested_mode = "preset"
            if requested_mode not in ("preset", "timed", "music"):
                requested_mode = existing.get("mode", "preset")
            merged["mode"] = requested_mode
            scenes[i] = normalize_scene(merged, i, cfg.get("rooms", []), cfg.get("bulbs", []))
            self._save_scenes(scenes)
            return True
        return False

    # ---------- runtime de scenes ----------

    def _notify_scene_runtime(self):
        self._notify_q.put(("scene_runtime", None))

    def _pending_command_active(self, host):
        """Vrai si l'anti-reclick de cette lampe est encore dans sa deadline."""
        with self._scene_lock:
            pending = self._pending_commands.get(host)
            return bool(pending and pending["deadline"] > time.monotonic())

    def _try_begin_manual_command(self, host, reclick_key=None):
        """Refuse uniquement la répétition de la même clé pendant son ACK.

        Une commande sans clé, ou avec une autre clé, suit le fonctionnement
        manuel normal et remplace l'éventuelle ancienne opération. Seules les
        commandes avec une clé créent un état pending visible pour l'UI.
        """
        with self._scene_lock:
            now = time.monotonic()
            pending = self._pending_commands.get(host)
            active = pending is not None and pending["deadline"] > now
            if (active and reclick_key is not None
                    and pending.get("key") == reclick_key):
                return None
            generation = self._begin_manual_command(host)
            if reclick_key is None:
                # Une autre commande manuelle supersede l'ancienne opération :
                # son anti-reclick ne doit pas rester artificiellement actif.
                self._pending_commands.pop(host, None)
            else:
                self._pending_commands[host] = {
                    "generation": generation,
                    "key": reclick_key,
                    "deadline": now + COMMAND_CONFIRM_TIMEOUT_S,
                }
            return generation

    def _clear_pending_command(self, host, generation=None):
        """Libère uniquement la génération attendue et notifie le thread UI."""
        with self._scene_lock:
            pending = self._pending_commands.get(host)
            if pending is None:
                return False
            if generation is not None and pending["generation"] != generation:
                return False
            self._pending_commands.pop(host, None)
        self._notify_q.put(("pending_changed", host))
        return True

    def _expire_pending_commands(self):
        """Timeout anti-reclick : garder le token réseau et son rollback tardif."""
        now = time.monotonic()
        with self._scene_lock:
            expired = [host for host, pending in self._pending_commands.items()
                       if pending["deadline"] <= now]
            for host in expired:
                self._pending_commands.pop(host, None)
        # Appelé depuis _drain_notify_q(), donc uniquement sur le thread Qt.
        for host in expired:
            row = self.model.find_row(host)
            if row >= 0:
                self.model.row_changed(row)

    def _manual_command_current(self, host, generation):
        with self._scene_lock:
            return self._manual_tokens.get(host) == generation

    def _begin_manual_command(self, host):
        """Invalide l'opération manuelle précédente sur cette lampe."""
        with self._scene_lock:
            self._manual_generation += 1
            generation = self._manual_generation
            self._manual_tokens[host] = generation
            return generation

    def _invalidate_manual_command(self, host):
        with self._scene_lock:
            self._manual_tokens.pop(host, None)
        self._clear_pending_command(host)

    def _scene_command_current(self, host, scene_id, generation):
        with self._scene_lock:
            return (self._scene_owners.get(host) == scene_id and
                    self._scene_tokens.get(host) == generation)

    def _flow_lock(self, host):
        with self._scene_lock:
            lock = self._scene_flow_locks.get(host)
            if lock is None:
                lock = threading.RLock()
                self._scene_flow_locks[host] = lock
            return lock

    def _mark_scene_flow_active(self, b, generation, duration_ms, source="scene"):
        """Mémorise une transition native qui pourrait encore tourner.

        ``source`` distingue les flows de scenes des flows manuals ; le serial
        reste commun pour qu'un ancien stop ne puisse jamais tuer le flow suivant.
        """
        with self._scene_lock:
            self._scene_flow_serial += 1
            serial = self._scene_flow_serial
            previous = self._scene_flow_active.get(b.host)
            self._scene_flow_active[b.host] = {
                "bulb": b,
                "generation": generation,
                "source": source,
                "serial": serial,
                "expires": None,       # fixé après l'ACK, pas pendant le limiter
                "stop_scheduled": False,
                # Une commande manuelle annulée avant envoi doit pouvoir
                # restaurer le flow précédent au lieu de le laisser orphelin.
                "previous": previous if source == "manual" else None,
            }
            return serial

    def _set_scene_flow_expiry(self, b, serial, duration_ms):
        with self._scene_lock:
            state = self._scene_flow_active.get(b.host)
            if state is not None and state["serial"] == serial:
                state["expires"] = time.monotonic() + max(0.05, duration_ms / 1000.0)
                state.pop("previous", None)  # le nouveau flow a pris le relais

    def _set_scene_flow_continuous(self, b, serial):
        """Conserve un flow sans échéance (Flow continu ou issue incertaine)."""
        with self._scene_lock:
            state = self._scene_flow_active.get(b.host)
            if state is not None and state["serial"] == serial:
                state["expires"] = None
                state.pop("previous", None)

    def _restore_previous_scene_flow(self, b, serial):
        """Restaure le flow précédent si la réservation `serial` n'a pas abouti."""
        with self._scene_lock:
            state = self._scene_flow_active.get(b.host)
            if state is None or state["serial"] != serial:
                return None
            previous = state.get("previous")
            if (previous is not None and
                    (previous["expires"] is None or
                     time.monotonic() < previous["expires"])):
                self._scene_flow_active[b.host] = previous
            else:
                self._scene_flow_active.pop(b.host, None)
                previous = None
            return previous

    def _clear_scene_flow_active(self, b, serial):
        with self._scene_lock:
            state = self._scene_flow_active.get(b.host)
            if state is not None and state["serial"] == serial:
                self._scene_flow_active.pop(b.host, None)

    def _discard_scene_flow(self, host):
        with self._scene_lock:
            self._scene_flow_active.pop(host, None)

    def _invalidate_scene_flow(self, host, schedule):
        """Programme l'arrêt d'un flow actif, sans I/O sur le thread UI."""
        with self._scene_lock:
            state = self._scene_flow_active.get(host)
            if state is None:
                return
            if (state["expires"] is not None and
                    time.monotonic() >= state["expires"]):
                if self._scene_flow_active.get(host) is state:
                    self._scene_flow_active.pop(host, None)
                return
            if not schedule or state.get("stop_scheduled"):
                return
            state["stop_scheduled"] = True
        self._pool.submit(self._stop_scene_flow_worker, state)

    def _stop_scene_flow_worker(self, state):
        try:
            self._stop_scene_flow_if_needed(state["bulb"],
                                             expected_serial=state["serial"])
        except CommandSuperseded:
            pass                   # une commande plus récente réessaiera le stop
        except BulbError as e:
            self._notify_q.put(("status", str(e)))
        finally:
            with self._scene_lock:
                current = self._scene_flow_active.get(state["bulb"].host)
                if current is state:
                    current["stop_scheduled"] = False

    def _stop_scene_flow_if_needed(self, b, expected_serial=None, current=None,
                                   sources=None):
        # Sérialise le stop avec le démarrage d'un éventuel flow suivant sur
        # cette lampe ; les autres lampes restent parallèles.
        with self._flow_lock(b.host):
            self._stop_scene_flow_if_needed_locked(b, expected_serial, current,
                                                   sources)

    def _stop_scene_flow_if_needed_locked(self, b, expected_serial=None, current=None,
                                          sources=None):
        """Arrête l'ancien flow avant fn(), dans le worker de la commande."""
        with self._scene_lock:
            # Un worker remplacé ne doit pas arrêter le flow de son successeur
            # pendant qu'il attendait le verrou de la lampe.
            if current is not None and not current():
                return
            state = self._scene_flow_active.get(b.host)
            if state is None:
                return
            if sources is not None and state.get("source", "scene") not in sources:
                return
            # Un worker planifié pour E1 ne doit jamais arrêter E2, même si E2
            # a pris le relais avant l'exécution de ce worker.
            if expected_serial is not None and state["serial"] != expected_serial:
                return
            if (state["expires"] is not None and
                    time.monotonic() >= state["expires"]):
                if self._scene_flow_active.get(b.host) is state:
                    self._scene_flow_active.pop(b.host, None)
                return
        # Ne pas garder _scene_lock pendant l'attente réseau. Le guard est
        # revérifié par Bulb.call sous le send_lock, juste avant sendall.
        def send_current():
            if current is not None and not current():
                return False
            with self._scene_lock:
                latest = self._scene_flow_active.get(b.host)
                return (latest is state and
                        (expected_serial is None or
                         latest["serial"] == expected_serial))

        if not send_current():
            raise CommandSuperseded()
        with call_cancellation(send_current, self._flow_lock(b.host)):
            state["bulb"].flow_stop()
        with self._scene_lock:
            if self._scene_flow_active.get(b.host) is state:
                self._scene_flow_active.pop(b.host, None)

    def _clear_scene_owner(self, host, schedule_flow_stop=True):
        with self._scene_lock:
            owner = self._scene_owners.pop(host, None)
            self._scene_tokens.pop(host, None)
            stop = self._step_stops.pop(host, None)
        if stop is not None:
            stop.set()               # réveille immédiatement l'attente entre les steps
        self._invalidate_scene_flow(host, schedule_flow_stop)
        if owner is not None:
            self._notify_scene_runtime()

    def _stop_scene_for_row(self, row):
        rec = self.model.row(row)
        if rec is not None:
            # Le worker de la commande manuelle fera le stop juste avant son fn().
            self._clear_scene_owner(rec["host"], schedule_flow_stop=False)

    @Slot(str, result=bool)
    def stopScene(self, scene_id):
        stops = []
        with self._scene_lock:
            hosts = [host for host, owner in self._scene_owners.items() if owner == scene_id]
            for host in hosts:
                self._scene_owners.pop(host, None)
                self._scene_tokens.pop(host, None)
                stop = self._step_stops.pop(host, None)
                if stop is not None:
                    stops.append(stop)
        for stop in stops:
            stop.set()
        for host in hosts:
            self._invalidate_scene_flow(host, True)
        if hosts:
            self._notify_scene_runtime()
            scene = next((s for s in self.scenes() if s.get("id") == scene_id), None)
            self._notify_q.put(("status", self._tr("scene_stopped",
                                                    name=(scene or {}).get("name", scene_id))))
        return bool(hosts)

    def _target_rows(self, target):
        """Résout le target au moment de l'Apply, sans figer la room avant."""
        target = target or {}
        target_type = target.get("type", "room")
        target_id = target.get("id", "")
        cfg = load_config()
        if target_type == "room":
            room = next((r for r in cfg.get("rooms", [])
                         if target_id in (r.get("id"), r.get("name"))), None)
            hosts = set((room or {}).get("bulbs", []))
        elif target_type == "light":
            hosts = {target_id}
        elif target_type == "lights":
            hosts = set(target.get("ids") or [])
        else:
            return []
        rows = []
        for i, rec in enumerate(self.model._rows):
            identifiers = {rec.get("id"), rec.get("host"), rec.get("yeelight_id")}
            if target_type == "room":
                match = rec.get("host") in hosts
            else:
                match = bool(identifiers.intersection(hosts))
            if match:
                rows.append(i)
        return rows

    @Slot(str, result=bool)
    def applyScene(self, scene_id):
        scene = next((s for s in self.scenes() if s.get("id") == scene_id), None)
        if scene is None:
            return False
        mode = scene.get("mode", "preset")
        if mode == "simple":
            mode = "preset"
        if mode not in ("preset", "timed"):
            return False
        if mode == "timed" and not scene.get("steps"):
            self._notify_q.put(("status", self._tr("scene_no_steps")))
            return False
        rows = []
        for row in self._target_rows(scene.get("target", {})):
            rec = self.model.row(row)
            if rec and rec.get("bulb") is not None and rec["bulb"].is_connected:
                rows.append(row)
        if not rows:
            self._notify_q.put(("status", self._tr("scene_no_target")))
            return False

        step_stops = {}
        old_stops = []
        with self._scene_lock:
            self._scene_generation += 1
            generation = self._scene_generation
            for row in rows:
                host = self.model.row(row)["host"]
                # Le premier worker de la nouvelle scene arrêtera l'ancien flow
                # avant d'envoyer sa propre commande.
                self._invalidate_scene_flow(host, False)
                # Une nouvelle scene invalide aussi les anciennes opérations
                # manuelles, y compris leurs éventuelles requêtes suivantes.
                self._manual_tokens.pop(host, None)
                self._clear_pending_command(host)
                # Remplacer le owner invalide aussi les workers de l'ancienne scene.
                old_stop = self._step_stops.pop(host, None)
                if old_stop is not None:
                    old_stops.append(old_stop)
                self._scene_owners[host] = scene_id
                self._scene_tokens[host] = generation
                if mode == "timed":
                    stop = threading.Event()
                    self._step_stops[host] = stop
                    step_stops[host] = stop
        for stop in old_stops:
            stop.set()
        self._notify_scene_runtime()
        scene = copy.deepcopy(scene)       # snapshot immutable pour les coordinateurs
        if mode == "preset":
            for row in rows:
                # Preset et Timed partagent le même full-state natif ; seul le
                # coordinateur de delays diffère entre les deux modes.
                self._send_scene_state(row, scene, generation,
                                       use_native_flow=True)
        else:
            for row in rows:
                host = self.model.row(row)["host"]
                threading.Thread(
                    target=self._run_steps,
                    args=(host, scene, generation, step_stops[host]),
                    name=f"yeelume-steps-{scene_id}-{host}", daemon=True).start()
        self._notify_q.put(("status", self._tr("scene_applied", name=scene.get("name", scene_id))))
        return True

    def _send_scene_state(self, row, scene, generation, state=None,
                           transition=None, bright_transition=None, effect=None,
                           on_done=None, use_native_flow=False):
        """Envoie un état Preset ou une step Timed sur une lampe.

        Les steps Timed peuvent utiliser une commande native set_scene/flow ;
        les firmwares sans support et les OFF à risque de flash gardent les
        commandes séparées. Les préférences Advanced restent utilisées.
        """
        rec, b = self._row_bulb(row)
        if not b:
            if on_done is not None:
                try:
                    on_done(False)
                except Exception:
                    pass
            return
        host = rec["host"]
        scene_id = scene["id"]
        values = state if state is not None else scene.get("preset", {})
        on = bool(values.get("on", True))
        brightness = max(1, min(100, int(values.get("brightness", 100))))
        color = values.get("color") or {"mode": "rgb", "value": "#FFFFFF"}
        model = b.props.get("model") or ""
        # Capture avant l'optimistic local : start_cf ne peut pas démarrer sur
        # une lampe OFF et le OFF natif doit savoir si la lampe était allumée.
        was_on = b.props.get("power") == "on"
        effect = self._effect_setting() if effect is None else effect
        if effect not in SUPPORTED_EFFECTS:
            effect = "smooth"
        if transition is None:
            transition = self._duration_setting()
        if bright_transition is None:
            bright_transition = transition
        transition = max(1, int(transition))
        bright_transition = max(1, int(bright_transition))
        ct_value = None
        rgb_value = None
        if color.get("mode") == "ct":
            ct_value = max(1700, min(6500, int(color.get("value", 4000))))
            if model.startswith("strip"):
                r, g, bb = self._kelvin_to_rgb(ct_value + self.STRIP_CT_OFFSET_K)
                rgb_value = (r << 16) | (g << 8) | bb
        else:
            rgb_value = int(str(color.get("value", "#FFFFFF")).lstrip("#"), 16)

        def current():
            return self._scene_command_current(host, scene_id, generation)

        def legacy_fn():
            if on and current():
                b.power(True, effect, transition)
            if current():
                b.bright(brightness, effect, bright_transition)
            if ct_value is not None and not model.startswith("strip"):
                if current():
                    b.ct(ct_value, effect, transition)
            elif current():
                b.rgb(rgb_value, effect=effect, duration=transition)
            if not on and current():
                b.power(False, effect, transition)

        def is_unsupported(error):
            message = str(error).lower()
            return any(marker in message for marker in (
                "not supported", "unknown method", "method not found",
                "invalid params", "invalid parameters"))

        def is_cancellation(error):
            message = str(error).lower()
            return any(marker in message for marker in (
                "commande annulée", "cancelled", "canceled"))

        # set_scene allume automatiquement une lampe OFF. Pour une step OFF,
        # on ne l'utilise que si la lampe est connue ON et en smooth : action=2
        # éteint après la transition. OFF déjà éteint ou sudden garde legacy_fn().
        native = (use_native_flow and
                  (on or (effect != "sudden" and was_on)) and
                  ((host, "scene_flow") not in self._unsupported or
                   (host, "start_flow") not in self._unsupported))
        flow_action = 1 if on else 2
        flow_mode = 2 if ct_value is not None and not model.startswith("strip") else 1
        flow_value = ct_value if flow_mode == 2 else rgb_value
        flow_duration = max(50, int(max(transition, bright_transition)))
        flow_expression = f"{flow_duration}, {flow_mode}, {flow_value}, {brightness}"

        def fn():
            if not native:
                legacy_fn()
                return

            if effect == "sudden":
                # Pas de flow persistant en sudden : set_scene applique la
                # couleur et la luminosité directement, et allume si nécessaire.
                fallback = False
                with self._flow_lock(host):
                    if (host, "scene_color") in self._unsupported:
                        fallback = True       # ne pas retenter un refus connu
                    else:
                        try:
                            b.scene_color(flow_value, brightness,
                                          mode="ct" if flow_mode == 2 else "rgb")
                        except BulbError as e:
                            if not is_unsupported(e):
                                raise
                            self._set_support(b, "scene_color", False)
                            fallback = True
                if fallback:
                    legacy_fn()
                return

            fallback = False
            with self._flow_lock(host):
                serial = self._mark_scene_flow_active(b, generation, flow_duration)
                try:
                    # Une seule requête pour la transition couleur/CT + brightness.
                    # Le helper tente start_cf uniquement si set_scene est refusé.
                    method = self._flow_with_fallback(
                        b, {"on": on, "brightness": brightness},
                        flow_expression, flow_action, was_on,
                        effect, transition, current=current)
                    if method == "legacy":
                        self._clear_scene_flow_active(b, serial)
                        fallback = True
                    else:
                        # Le delay local commence après l'ACK, comme pour les
                        # autres steps, quel que soit la méthode qui a réussi.
                        self._set_scene_flow_expiry(b, serial, flow_duration)
                except CommandSuperseded:
                    self._clear_scene_flow_active(b, serial)
                    raise
                except BulbError as e:
                    if not is_unsupported(e):
                        # Notamment quota/timeouts : ne pas multiplier les requêtes
                        # avec un fallback immédiat. Une annulation avant envoi,
                        # en revanche, ne laisse aucun flow à arrêter.
                        if is_cancellation(e):
                            self._clear_scene_flow_active(b, serial)
                        else:
                            self._set_scene_flow_expiry(b, serial, flow_duration)
                        raise
                    self._clear_scene_flow_active(b, serial)
                    fallback = True
                except Exception:
                    self._set_scene_flow_expiry(b, serial, flow_duration)
                    raise
            if fallback:
                legacy_fn()

        def local(bulb):
            bulb.props.update({"power": "on" if on else "off", "bright": str(brightness)})
            if ct_value is not None:
                bulb.props.update({"ct": str(ct_value), "color_mode": "1"})
                if rgb_value is not None:
                    bulb.props.update({"rgb": str(rgb_value)})
            else:
                bulb.props.update({"rgb": str(rgb_value), "color_mode": "2"})

        self._send(row, fn, "", local, source="scene",
                   scene_id=scene_id, generation=generation, on_done=on_done)

    def _ui_scene_step(self, host, scene_id, generation, scene, step,
                       done_event, result):
        """Exécute une step sur le thread principal, sans I/O dans ce thread."""
        def finish(ok):
            result["ok"] = bool(ok)       # pas de signal Qt depuis le worker
            done_event.set()

        if not self._scene_command_current(host, scene_id, generation):
            finish(False)
            return
        row = self.model.find_row(host)
        if row < 0:
            finish(False)
            return
        self._send_scene_state(row, scene, generation, state=step, on_done=finish,
                               use_native_flow=True)

    @staticmethod
    def _step_delay_ms(step):
        try:
            value = int(step.get("delay", STEP_DELAY_MIN_MS))
        except (TypeError, ValueError):
            value = STEP_DELAY_MIN_MS
        return max(STEP_DELAY_MIN_MS, min(STEP_DELAY_MAX_MS, value))

    def _run_steps(self, host, scene, generation, stop):
        """Exécute les steps puis attend leur delay, sans I/O dans ce thread."""
        scene_id = scene["id"]

        def current():
            return (not stop.is_set() and
                    self._scene_command_current(host, scene_id, generation))

        def execute(step):
            done_event = threading.Event()
            result = {}
            self._notify_q.put(("scene_step", host, scene_id, generation,
                                scene, step, done_event, result))
            while not done_event.wait(0.05):
                if not current():
                    return False
            return bool(result.get("ok", False))

        try:
            steps = [step for step in scene.get("steps", [])
                     if isinstance(step, dict)]
            if not steps:
                return
            end_mode = scene.get("playback", {}).get("end_mode", "hold")
            if end_mode not in ("hold", "repeat"):
                end_mode = "hold"
            while current():
                for step in steps:
                    if not current() or not execute(step):
                        return
                    # Le delay commence après les ACK de la step, y compris
                    # après la dernière avant de terminer ou de répéter.
                    if stop.wait(self._step_delay_ms(step) / 1000.0):
                        return
                    if not current():
                        return
                if end_mode != "repeat":
                    return
        finally:
            # Le handler main-thread vérifie le token avant de clear l'owner.
            self._notify_q.put(("steps_finished", host, scene_id, generation))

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
