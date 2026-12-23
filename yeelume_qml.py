#!/usr/bin/env python3
"""
yeelume_qml.py — YeeLume, application QML (PySide6) pour contrôler les lampes Yeelight.

Lancement :  python3 yeelume_qml.py        (--smoke-test pour test headless)
UI        :  qml/main.qml + composants QML (panneaux, dialogs, ColorWheel)
Lib       :  yeelume_core/ (protocole, découverte, config)

Architecture anti-freeze :
  - AUCUNE I/O réseau sur le thread principal (connexions en pool de threads)
  - AUCUN signal Qt émis depuis un thread (bug PySide6 : émettre vers le modèle/QML
    depuis un thread Python fait spinner le thread principal). Toutes les infos
    remontent via une queue.Queue consommée par des QTimer sur le thread principal
    (25 ms pour la queue, 250 ms pour les snapshots), seuls à émettre
    dataChanged / modelReset / statusMessage.
  - l'app ignore SIGTSTP/SIGTTIN/SIGTTOU (pas de freeze par job control terminal)
"""
import json
import os
import queue
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import QObject, Slot, Signal, QTimer, Property

from yeelume import (Bulb, BulbError, CommandSuperseded, discover, load_config,
                     save_config, call_cancellation, call_background, reconcile_bulbs)

from yeelume_desktop.app import run_app
from yeelume_desktop.arbiter import CommandArbiter
from yeelume_desktop.colors import STRIP_CT_OFFSET_K as _STRIP_CT_OFFSET_K
from yeelume_desktop.colors import display_hex, kelvin_to_rgb
from yeelume_desktop.diagnostics import DiagnosticController, DiagnosticDependencies
from yeelume_desktop.lights import LightController
from yeelume_desktop.rooms import RoomController
from yeelume_desktop.scene_store import SceneStore
from yeelume_desktop.scene_runner import SceneRunner
from yeelume_desktop.constants import SUPPORTED_EFFECTS
from yeelume_desktop.models import BulbModel
from yeelume_desktop.provisioning import ProvisioningController
from yeelume_desktop.translations import TRANSLATIONS
from yeelume_desktop.utils import int_or as _int_or

# Ré-exports temporaires pour les harnesses existants.
from yeelume_desktop.app import dark_palette, wheel_png_path
from yeelume_desktop.models import ROLE_KEYS, ROLES

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONNECT_TIMEOUT = 2.5
COMMAND_CONFIRM_TIMEOUT_S = 5.0
PROPS_REFRESH = ["power", "bright", "color_mode", "ct", "rgb", "hue", "sat", "name", "model", "fw_ver", "flowing", "flow_params", "delayoff"]
UI_TICK_MS = 250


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
        self.arbiter = CommandArbiter(
            model=self.model,
            pool=self._pool,
            notify_q=self._notify_q,
            confirm_timeout=lambda: COMMAND_CONFIRM_TIMEOUT_S,
        )
        # Alias temporaires pour les harnesses et les appelants existants.
        self._scene_lock = self.arbiter._scene_lock
        self._scene_owners = self.arbiter._scene_owners
        self._scene_tokens = self.arbiter._scene_tokens
        self._manual_tokens = self.arbiter._manual_tokens
        self._pending_commands = self.arbiter._pending_commands
        self._step_stops = self.arbiter._step_stops
        self._scene_flow_active = self.arbiter._scene_flow_active
        self._scene_flow_locks = self.arbiter._scene_flow_locks
        self.diagnostics = DiagnosticController(DiagnosticDependencies(
            model=self.model,
            pool=self._pool,
            notify=self._notify_q.put,
            translate=self._tr,
            stop_scene_for_row=self._stop_scene_for_row,
            invalidate_manual_command=self._invalidate_manual_command,
            begin_manual_command=self._begin_manual_command,
            manual_command_current=self._manual_command_current,
            flow_lock=self._flow_lock,
            stop_scene_flow_if_needed=self._stop_scene_flow_if_needed,
        ))
        self.provisioning = ProvisioningController(
            notify=self._notify_q.put,
            translate=self._tr,
            discover=lambda: self.discover(),
        )
        self.lights = LightController(
            model=self.model,
            row_bulb=self._row_bulb,
            translate=self._tr,
            dispatch=lambda *args, **kwargs: self._send(*args, **kwargs),
            effect_setting=self._effect_setting,
            duration_setting=self._duration_setting,
            set_support=self._set_support,
            unsupported=self._unsupported,
            scene_lock=self._scene_lock,
            scene_flow_active=self._scene_flow_active,
            mark_scene_flow_active=self._mark_scene_flow_active,
            restore_previous_scene_flow=self._restore_previous_scene_flow,
            set_scene_flow_expiry=self._set_scene_flow_expiry,
            set_scene_flow_continuous=self._set_scene_flow_continuous,
            stop_scene_flow_if_needed=self._stop_scene_flow_if_needed,
        )
        self.room_controller = RoomController(
            model=self.model,
            notify_q=self._notify_q,
            translate=self._tr,
            lights=self.lights,
        )
        self.scene_store = SceneStore(
            notify_q=self._notify_q,
            translate=self._tr,
        )
        self.scene_runner = SceneRunner(
            model=self.model,
            notify_q=self._notify_q,
            translate=self._tr,
            row_bulb=self._row_bulb,
            dispatch=lambda *args, **kwargs: self._send(*args, **kwargs),
            effect_setting=self._effect_setting,
            duration_setting=self._duration_setting,
            set_support=self._set_support,
            unsupported=self._unsupported,
            scenes=lambda: self.scenes(),
            lights=self.lights,
            arbiter=self.arbiter,
        )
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
                self.scene_runner._ui_scene_step(*item[1:])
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

    # ---------- émulation température pour les strips (RGB only) ----------

    # les strips rendent trop "chaud" à K égal : on décale de +1000 K pour que
    # la couleur émulée matche visuellement les ampoules color/colora
    STRIP_CT_OFFSET_K = _STRIP_CT_OFFSET_K

    @staticmethod
    def _kelvin_to_rgb(k):
        return kelvin_to_rgb(k)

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
            "rgbHex": f"#{self.lights._rgb_value(p.get('rgb')):06X}",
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
    @Slot(int, str, "QVariantList", result=bool)
    def runDiagnostic(self, row, method, params):
        return self.diagnostics.run(row, method, params)

    # ---------- provisioning wizard (lampe reset, softAP) ----------
    @Slot()
    def scanAps(self):
        self.provisioning.scan_aps()

    @Slot(str)
    def joinAp(self, ssid):
        self.provisioning.join_ap(ssid)

    @Slot(str, str)
    def runOnboard(self, ssid, psk):
        self.provisioning.run_onboard(ssid, psk)

    @Slot(str, str, bool, result=bool)
    def lanctl(self, ip, device_id, on):
        return self.provisioning.lanctl(ip, device_id, on)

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

    # ---------- commandes lampes ----------
    @Slot(int, bool)
    def setPower(self, row, on):
        return self.lights.setPower(row, on)

    @Slot(int)
    def togglePower(self, row):
        return self.lights.togglePower(row)

    @Slot(int, int)
    def setBrightness(self, row, v):
        return self.lights.setBrightness(row, v)

    @Slot(int, str)
    def setColor(self, row, hexstr):
        return self.lights.setColor(row, hexstr)

    @Slot(int, int)
    @Slot(int, int, int)
    def setCt(self, row, k, bright=None):
        return self.lights.setCt(row, k, bright)

    @Slot(int, bool, int, str, int, result=bool)
    @Slot(int, bool, int, str, int, bool, result=bool)
    def setLightState(self, row, on, brightness, mode, value, power_change=False):
        return self.lights.setLightState(row, on, brightness, mode, value, power_change)

    @Slot(int, bool)
    def setFlow(self, row, on):
        return self.lights.setFlow(row, on)

    @Slot(int, int)
    def setDelayoff(self, row, minutes):
        return self.lights.setDelayoff(row, minutes)

    @Slot()
    def allOn(self):
        return self.lights.allOn()

    @Slot()
    def allOff(self):
        return self.lights.allOff()

    @Slot(int)
    def allBrightness(self, v):
        return self.lights.allBrightness(v)

    @Slot(str)
    def allColor(self, hexstr):
        return self.lights.allColor(hexstr)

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
        return self.room_controller.rooms()

    @Slot(str, str, "QVariantList")
    def createRoom(self, name, emoji, hosts):
        return self.room_controller.createRoom(name, emoji, hosts)

    @Slot(str, str, str, "QVariantList")
    def updateRoom(self, oldName, name, emoji, hosts):
        return self.room_controller.updateRoom(oldName, name, emoji, hosts)

    @Slot(str)
    def deleteRoom(self, name):
        return self.room_controller.deleteRoom(name)

    # ---------- scenes ----------
    @Slot(result="QVariantList")
    def scenes(self):
        return self.scene_store.scenes()

    @Slot(result=int)
    def createScene(self):
        return self.scene_store.createScene()

    @Slot(result=str)
    def newStepId(self):
        return self.scene_store.newStepId()

    @Slot(int, str, result=bool)
    def renameScene(self, index, name):
        return self.scene_store.renameScene(index, name)

    @Slot(str, "QVariantMap", result=bool)
    def updateScene(self, scene_id, data):
        return self.scene_store.updateScene(scene_id, data)

    # ---------- arbitrage des commandes ----------
    def _notify_scene_runtime(self):
        return self.arbiter._notify_scene_runtime()

    def _pending_command_active(self, host):
        return self.arbiter._pending_command_active(host)

    def _try_begin_manual_command(self, host, reclick_key=None):
        return self.arbiter._try_begin_manual_command(host, reclick_key)

    def _clear_pending_command(self, host, generation=None):
        return self.arbiter._clear_pending_command(host, generation)

    def _expire_pending_commands(self):
        return self.arbiter._expire_pending_commands()

    def _manual_command_current(self, host, generation):
        return self.arbiter._manual_command_current(host, generation)

    def _begin_manual_command(self, host):
        return self.arbiter._begin_manual_command(host)

    def _invalidate_manual_command(self, host):
        return self.arbiter._invalidate_manual_command(host)

    def _scene_command_current(self, host, scene_id, generation):
        return self.arbiter._scene_command_current(host, scene_id, generation)

    def _flow_lock(self, host):
        return self.arbiter._flow_lock(host)

    def _mark_scene_flow_active(self, b, generation, duration_ms, source="scene"):
        return self.arbiter._mark_scene_flow_active(b, generation, duration_ms, source)

    def _set_scene_flow_expiry(self, b, serial, duration_ms):
        return self.arbiter._set_scene_flow_expiry(b, serial, duration_ms)

    def _set_scene_flow_continuous(self, b, serial):
        return self.arbiter._set_scene_flow_continuous(b, serial)

    def _restore_previous_scene_flow(self, b, serial):
        return self.arbiter._restore_previous_scene_flow(b, serial)

    def _clear_scene_flow_active(self, b, serial):
        return self.arbiter._clear_scene_flow_active(b, serial)

    def _discard_scene_flow(self, host):
        return self.arbiter._discard_scene_flow(host)

    def _invalidate_scene_flow(self, host, schedule):
        return self.arbiter._invalidate_scene_flow(host, schedule)

    def _stop_scene_flow_worker(self, state):
        return self.arbiter._stop_scene_flow_worker(state)

    def _stop_scene_flow_if_needed(self, b, expected_serial=None, current=None,
                                   sources=None):
        return self.arbiter._stop_scene_flow_if_needed(
            b, expected_serial, current, sources
        )

    def _stop_scene_flow_if_needed_locked(self, b, expected_serial=None, current=None,
                                          sources=None):
        return self.arbiter._stop_scene_flow_if_needed_locked(
            b, expected_serial, current, sources
        )

    def _clear_scene_owner(self, host, schedule_flow_stop=True):
        return self.arbiter._clear_scene_owner(host, schedule_flow_stop)

    def _stop_scene_for_row(self, row):
        return self.arbiter._stop_scene_for_row(row)

    # ---------- exécution des scènes ----------
    @Slot(str, result=bool)
    def stopScene(self, scene_id):
        return self.scene_runner.stopScene(scene_id)

    @Slot(str, result=bool)
    def applyScene(self, scene_id):
        return self.scene_runner.applyScene(scene_id)

    def _send_scene_state(self, row, scene, generation, state=None,
                           transition=None, bright_transition=None, effect=None,
                           on_done=None, use_native_flow=False):
        return self.scene_runner._send_scene_state(
            row, scene, generation, state, transition, bright_transition,
            effect, on_done, use_native_flow
        )

    def _run_steps(self, host, scene, generation, stop):
        return self.scene_runner._run_steps(host, scene, generation, stop)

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
        return self.room_controller.roomSetPower(name, on)

    @Slot(str, int)
    def roomSetBrightness(self, name, v):
        return self.room_controller.roomSetBrightness(name, v)

    @Slot(str, str)
    def roomSetColor(self, name, hexstr):
        return self.room_controller.roomSetColor(name, hexstr)

    @Slot(str, int)
    def roomSetCt(self, name, k):
        return self.room_controller.roomSetCt(name, k)

    @Slot(str, bool)
    def roomSetFlow(self, name, on):
        return self.room_controller.roomSetFlow(name, on)


def main():
    return run_app(Backend, APP_DIR)


if __name__ == "__main__":
    sys.exit(main())
