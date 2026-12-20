#!/usr/bin/env python3
"""
yeelume.py — client pour lampes Yeelight + découverte réseau local.

Protocole "Yeelight WiFi LED" :
  - socket TCP persistant, port 55443
  - une requête JSON par ligne, terminée par \r\n :
        {"id": 1, "method": "set_power", "params": ["on", "smooth", 400]}
  - réponses : {"id": 1, "result": ["ok"]}  ou  {"id": 1, "error": {...}}
  - notifications push (état qui change) : {"method": "props", "params": {...}}

Spec : https://www.yeelight.com/download/Yeelight_Inter-Operation_Spec.pdf
"""
import concurrent.futures
from contextlib import contextmanager, nullcontext
import contextvars
import ipaddress
import json
import os
import socket
import threading
import time
import uuid
from urllib.parse import urlparse

DEFAULT_PORT = 55443
SSDP_PORT = 1982
SSDP_GROUP = "239.255.255.250"
try:
    SSDP_TIMEOUT = max(0.0, float(os.environ.get("YEELUME_SSDP_TIMEOUT", "1")))
except ValueError:
    SSDP_TIMEOUT = 1.0
# Une commande par seconde et par lampe (60/min), pas une enveloppe à consommer.
# 0 désactive l'attente, uniquement pour les tests ou un usage explicitement configuré.
try:
    COMMAND_INTERVAL_SECONDS = max(0.0, float(os.environ.get(
        "YEELUME_COMMAND_INTERVAL_SECONDS", "1")))
except ValueError:
    COMMAND_INTERVAL_SECONDS = 1.0


def _default_config_dir():
    """Dossier de config. Sur Android (p4a), HOME n'est pas fiable (/data non
    writable) : on prend le cwd (= files/app) en priorité, c'est le dossier privé
    de l'app. Sinon ~/.config/yeelume classique."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    home = os.path.expanduser("~")
    candidates = []
    if "ANDROID_DATA" in os.environ:
        candidates.append(os.path.join(os.getcwd(), ".config", "yeelume"))
    if xdg:
        candidates.append(os.path.join(xdg, "yeelume"))
    candidates.append(os.path.join(home, ".config", "yeelume"))
    android_files = os.environ.get("ANDROID_ARGUMENT") or os.environ.get("ANDROID_PRIVATE")
    if android_files:
        candidates.append(os.path.join(android_files, ".config", "yeelume"))
    candidates.append(os.path.join(os.getcwd(), ".yeelume-config"))
    for c in candidates:
        try:
            os.makedirs(c, exist_ok=True)
            probe = os.path.join(c, ".writable")
            with open(probe, "w") as f:
                f.write("ok")
            os.remove(probe)
            return c
        except OSError:
            continue
    return candidates[0]


CONFIG_DIR = os.environ.get("YEELUME_CONFIG_DIR") or _default_config_dir()
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
LEGACY_CONFIG_DIR = os.path.expanduser("~/.config/yeelight-kde")


def _migrate_legacy_config():
    """Ancienne config en ~/.config/yeelight-kde : on la renomme une fois."""
    if not os.path.exists(CONFIG_DIR) and os.path.exists(LEGACY_CONFIG_DIR):
        try:
            os.rename(LEGACY_CONFIG_DIR, CONFIG_DIR)
        except OSError:
            pass

PROPS_ALL = ["power", "bright", "color_mode", "ct", "rgb", "hue", "sat", "name", "model", "fw_ver"]
PROPS_STATE = ["power", "bright", "color_mode", "ct", "rgb", "hue", "sat", "name"]

# les strips (model "strip*") n'ont pas de mode CT : on émule par une couleur RGB,
# avec un décalage de +1000 K sinon ils paraissent trop chauds vs les ampoules
STRIP_CT_OFFSET_K = 1000


def kelvin_to_rgb(k):
    """Approximation de Tanner Helland : Kelvin -> (r, g, b) 0-255."""
    import math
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
    return (max(0, min(255, int(r))), max(0, min(255, int(g))), max(0, min(255, int(b))))

DEFAULT_CONFIG = {
    "bulbs": [],            # [{"ip", "id" local, "yeelight_id" SSDP, "name"}]
    "rooms": [],            # [{"name": "Salon", "bulbs": ["192.168.1.40", ...]}]
    "scenes": [],           # [{"name": "New scene", ...}] — future actions de scene
    "subnets": "auto",      # "auto" ou ["192.168.1.0/24", ...]
    "effect": "smooth",     # smooth | sudden
    "duration": 400,        # ms pour les transitions "smooth"
    "language": "en",       # langue de l'UI (défaut anglais si rien de choisi)
}


SCENE_VERSION = 3
STEP_DELAY_MIN_MS = 1000
STEP_DELAY_MAX_MS = 60000


def new_id(prefix):
    """Identifiant opaque local pour une scene, une room ou une lampe."""
    return f"{prefix}_{uuid.uuid4().hex}"


def normalize_yeelight_id(value):
    """Normalise l'ID matériel SSDP sans confondre avec l'ID local YeeLume."""
    value = str(value or "").strip().lower()
    if not value:
        return None
    if value.startswith("0x"):
        return value
    # Certains firmwares peuvent omettre le préfixe ; conserver les zéros.
    if all(c in "0123456789abcdef" for c in value):
        return "0x" + value
    return value


def _config_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _config_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "on", "yes")
    return bool(value)


def _normalize_color(color):
    if isinstance(color, str):
        color = {"mode": "rgb", "value": color}
    if not isinstance(color, dict):
        color = {}
    if color.get("mode") == "ct":
        return {"mode": "ct", "value": max(1700, min(6500, _config_int(color.get("value"), 4000)))}
    value = color.get("value", "#FFFFFF")
    if isinstance(value, int):
        value = f"#{value:06X}"
    value = str(value)
    if not value.startswith("#"):
        value = "#" + value
    try:
        value = f"#{int(value.lstrip('#'), 16):06X}"
    except ValueError:
        value = "#FFFFFF"
    return {"mode": "rgb", "value": value.upper()}


def normalize_scene(scene, index=0, rooms=None, bulbs=None):
    """Normalise une scene v3 et migre les anciens champs Simple/Timed."""
    rooms = rooms or []
    bulbs = bulbs or []
    s = dict(scene) if isinstance(scene, dict) else {}
    name = str(s.get("name") or "New scene").strip() or "New scene"
    s["name"] = name
    s["id"] = str(s.get("id") or f"scene:{name}")
    version = _config_int(s.get("version"), SCENE_VERSION)
    raw_mode = str(s.get("mode") or "preset")
    s["mode"] = "preset" if raw_mode == "simple" else raw_mode

    target = s.get("target")
    if isinstance(target, str):
        # Les premières versions pouvaient stocker directement un nom de room
        # ou une IP. On détecte les deux avant de converger vers un ID opaque.
        legacy_id = target
        if any(legacy_id in (r.get("id"), r.get("name")) for r in rooms):
            target = {"type": "room", "id": legacy_id}
        elif any(legacy_id in (b.get("id"), b.get("ip")) for b in bulbs):
            target = {"type": "light", "id": legacy_id}
        else:
            target = {"type": "room" if rooms else "light", "id": legacy_id}
    target = dict(target) if isinstance(target, dict) else {}
    target_type = target.get("type") or (
        "light" if target.get("host") or target.get("ip") else ("room" if rooms else "light"))
    target_id = (target.get("id") or target.get("name") or
                 target.get("host") or target.get("ip") or "")
    # MIGRATION : accepter les anciens targets basés sur un nom ou une IP.
    if target_type == "room":
        for room in rooms:
            if target_id in (room.get("id"), room.get("name")):
                target_id = room.get("id") or room.get("name")
                break
    elif target_type == "light":
        for bulb in bulbs:
            if target_id in (bulb.get("id"), bulb.get("ip"), bulb.get("yeelight_id")):
                target_id = bulb.get("id") or bulb.get("ip")
                break
    if not target_id:
        if target_type == "room" and rooms:
            target_id = rooms[0].get("id") or rooms[0].get("name", "")
        elif bulbs:
            target_type = "light"
            target_id = bulbs[0].get("id") or bulbs[0].get("ip", "")
    target["type"] = target_type
    target["id"] = target_id
    target.pop("name", None)
    target.pop("host", None)
    target.pop("ip", None)
    s["target"] = target

    raw_preset = s.get("preset")
    if not isinstance(raw_preset, dict):
        raw_preset = s.get("simple")       # legacy v2
    preset = dict(raw_preset) if isinstance(raw_preset, dict) else {}
    preset["on"] = _config_bool(preset.get("on"), True)
    preset["color"] = _normalize_color(preset.get("color"))
    preset["brightness"] = max(1, min(100, _config_int(preset.get("brightness"), 100)))
    s["preset"] = preset
    s.pop("simple", None)

    # Timed v3 : une liste ordonnée de steps. Les anciennes timelines ne sont
    # volontairement pas converties : leur liste de steps repart vide.
    raw_steps = s.get("steps")
    steps = []
    used_step_ids = set()
    if isinstance(raw_steps, (list, tuple)):
        for i, raw in enumerate(raw_steps):
            step = dict(raw) if isinstance(raw, dict) else {}
            step_id = str(step.get("id") or f"{s['id']}:step:{i}")
            if step_id in used_step_ids:
                step_id = f"{step_id}:{i}"
            used_step_ids.add(step_id)
            step["id"] = step_id
            step["on"] = _config_bool(step.get("on"), preset["on"])
            step["brightness"] = max(1, min(100, _config_int(
                step.get("brightness"), preset["brightness"])))
            step["color"] = _normalize_color(step.get("color") or preset["color"])
            step["delay"] = max(STEP_DELAY_MIN_MS, min(
                STEP_DELAY_MAX_MS,
                _config_int(step.get("delay"), STEP_DELAY_MIN_MS)))
            steps.append(step)
    s["steps"] = steps
    s.pop("timeline", None)
    s.pop("timed", None)

    raw_playback = s.get("playback")
    playback = dict(raw_playback) if isinstance(raw_playback, dict) else {}
    playback["on_manual"] = playback.get("on_manual", "stop")
    legacy_repeat = _config_bool(playback.get("repeat"), False)
    end_mode = playback.get("end_mode")
    if end_mode == "pingpong":
        end_mode = "hold"       # le nouveau modèle ne conserve que Hold/Repeat
    if end_mode not in ("hold", "repeat"):
        end_mode = "repeat" if legacy_repeat else "hold"
    playback["end_mode"] = end_mode
    # Ancien champ conservé comme miroir pour les configs v1.
    playback["repeat"] = end_mode == "repeat"
    s["playback"] = playback
    s["version"] = max(version, SCENE_VERSION)
    return s


def normalize_config(cfg):
    """Ajoute les IDs et les défauts de scenes, y compris aux vieux configs."""
    out = dict(cfg)
    bulbs = []
    for i, raw in enumerate(cfg.get("bulbs") or []):
        bulb = dict(raw) if isinstance(raw, dict) else {"ip": str(raw)}
        bulb["id"] = str(bulb.get("id") or f"bulb:{bulb.get('ip', i)}")
        # ID matériel SSDP, distinct de l'ID local utilisé par les scenes.
        yeelight_id = normalize_yeelight_id(bulb.get("yeelight_id"))
        if yeelight_id:
            bulb["yeelight_id"] = yeelight_id
        else:
            bulb.pop("yeelight_id", None)
        bulbs.append(bulb)
    rooms = []
    for i, raw in enumerate(cfg.get("rooms") or []):
        room = dict(raw) if isinstance(raw, dict) else {"name": str(raw)}
        room["id"] = str(room.get("id") or f"room:{room.get('name', i)}")
        room["bulbs"] = list(room.get("bulbs") or [])
        rooms.append(room)
    scenes = []
    used_ids = set()
    for i, raw in enumerate(cfg.get("scenes") or []):
        scene = normalize_scene(raw, i, rooms, bulbs)
        if scene["id"] in used_ids:
            scene["id"] = f"{scene['id']}:{i}"
        used_ids.add(scene["id"])
        scenes.append(scene)
    out["bulbs"] = bulbs
    out["rooms"] = rooms
    out["scenes"] = scenes
    return out


class BulbError(Exception):
    pass


class CommandSuperseded(BulbError):
    """Une commande en attente a été remplacée par une plus récente."""


_CALL_CANCEL_CHECK = contextvars.ContextVar("yeelume_call_cancel_check", default=None)
_CALL_SEND_LOCK = contextvars.ContextVar("yeelume_call_send_lock", default=None)
_CALL_BACKGROUND = contextvars.ContextVar("yeelume_call_background", default=False)


@contextmanager
def call_background():
    """Marque une lecture/sonde qui doit céder la place aux commandes user."""
    token = _CALL_BACKGROUND.set(True)
    try:
        yield
    finally:
        _CALL_BACKGROUND.reset(token)


@contextmanager
def call_cancellation(check, send_lock=None):
    """Contexte worker : annulation et sérialisation courte du send.

    ``send_lock`` n'est pris que autour du ``sendall`` dans :meth:`Bulb.call`.
    L'attente du limiteur et de l'ACK reste hors verrou pour qu'une commande plus
    récente puisse remplacer une ancienne. Le token est revérifié sous le verrou,
    juste avant l'écriture, pour fermer la course stop/démarrage d'un flow.
    """
    token = _CALL_CANCEL_CHECK.set(check)
    lock_token = _CALL_SEND_LOCK.set(send_lock)
    try:
        yield
    finally:
        _CALL_SEND_LOCK.reset(lock_token)
        _CALL_CANCEL_CHECK.reset(token)


class CommandRateLimiter:
    """Espace les envois JSON-RPC d'une lampe et ne garde que le dernier en attente.

    Le premier appel est immédiat. Ensuite, deux envois sont séparés par
    ``interval`` secondes. Si plusieurs appels attendent le même créneau, seul
    le plus récent est conservé ; les autres lèvent :class:`CommandSuperseded`.
    L'attente reste dans le thread appelant (un worker pour l'app QML), jamais
    dans la boucle Qt. Une commande dont le créneau est déjà attribué ou qui
    est partie n'est pas rappelée. Avec ``replace=False`` (lectures/sondes de
    fond), l'appel cède s'il existe déjà une commande en attente ; une
    commande utilisateur normale pourra toujours remplacer cette sonde.
    """

    def __init__(self, interval=COMMAND_INTERVAL_SECONDS, clock=None):
        self.interval = max(0.0, float(interval))
        self._clock = clock or time.monotonic
        self._condition = threading.Condition()
        self._next_send = 0.0
        self._ticket = 0
        self._waiter = None       # ticket du seul appel en attente autorisé

    def acquire(self, cancel_check=None, replace=True):
        """Réserve un créneau, False si annulé, ou lève CommandSuperseded.

        ``replace=False`` est réservé aux tâches de fond : elles ne remplacent
        jamais une commande qui attend déjà.
        """
        if self.interval <= 0:
            return cancel_check is None or bool(cancel_check())
        with self._condition:
            # Un worker annulé ne doit jamais évincer la commande valide en attente.
            if cancel_check is not None and not cancel_check():
                return False
            if not replace and self._waiter is not None:
                raise CommandSuperseded("tâche de fond différée")
            self._ticket += 1
            ticket = self._ticket
            # Une nouvelle arrivée remplace immédiatement l'ancienne commande en attente.
            self._waiter = ticket
            self._condition.notify_all()
            while True:
                if cancel_check is not None and not cancel_check():
                    if self._waiter == ticket:
                        self._waiter = None
                    self._condition.notify_all()
                    return False
                if self._waiter != ticket:
                    raise CommandSuperseded("commande remplacée par une plus récente")
                now = self._clock()
                if now >= self._next_send:
                    self._next_send = now + self.interval
                    self._waiter = None
                    self._condition.notify_all()
                    return True
                wait = max(0.001, self._next_send - now)
                # Le polling borné permet à Stop de réveiller un worker même si
                # personne ne notifie la condition.
                self._condition.wait(min(wait, 0.1))

    def reset(self):
        with self._condition:
            self._ticket += 1
            self._waiter = None
            self._next_send = 0.0
            self._condition.notify_all()


_COMMAND_LIMITERS = {}
_COMMAND_LIMITERS_LOCK = threading.Lock()


def _command_limiter_for(host, port):
    """Partage le limiter entre toutes les connexions YeeLume d'une même lampe."""
    key = (host, port)
    with _COMMAND_LIMITERS_LOCK:
        limiter = _COMMAND_LIMITERS.get(key)
        if limiter is None:
            limiter = CommandRateLimiter()
            _COMMAND_LIMITERS[key] = limiter
        return limiter


def reset_command_rate_limiters():
    """Réinitialise les limiters (utile pour les tests)."""
    with _COMMAND_LIMITERS_LOCK:
        limiters = list(_COMMAND_LIMITERS.values())
        _COMMAND_LIMITERS.clear()
    for limiter in limiters:
        limiter.reset()


class Bulb:
    """Une lampe Yeelight, avec socket persistant + thread de lecture."""

    def __init__(self, host, port=DEFAULT_PORT, name=None, timeout=4.0,
                 rate_limiter=None, yeelight_id=None):
        self.host = host
        self.port = port
        self.name = name or host
        self.timeout = timeout
        self.yeelight_id = normalize_yeelight_id(yeelight_id)
        self.ssdp = None
        self._rate_limiter = (rate_limiter if rate_limiter is not None
                              else _command_limiter_for(host, port))
        self.props = {}                 # dernières propriétés connues
        self._sock = None
        self._lock = threading.Lock()
        self._id = 0
        self._pending = {}              # id -> (Event, holder)
        self._listeners = []            # callbacks(bulb, params) pour les notifs "props"
        self._disconnect_listeners = [] # callbacks(bulb) quand le socket se ferme
        self._closed = False
        self.connect()

    @classmethod
    def from_discovery(cls, record, default_port=DEFAULT_PORT):
        """Construit une entrée SSDP sans ouvrir de socket TCP.

        Elle permet de sauver l'ID même si le port de contrôle ne répond pas
        pendant le scan ; le backend réessaiera la connexion au refresh.
        """
        b = cls.__new__(cls)
        b.host = record["host"]
        b.port = record.get("port") or default_port
        b.name = b.host
        b.timeout = 4.0
        b.yeelight_id = normalize_yeelight_id(record.get("yeelight_id"))
        b.ssdp = dict(record)
        b.props = dict(record.get("props") or {})
        b._rate_limiter = _command_limiter_for(b.host, b.port)
        b._sock = None
        b._lock = threading.Lock()
        b._id = 0
        b._pending = {}
        b._listeners = []
        b._disconnect_listeners = []
        b._closed = True
        return b

    def _apply_discovery(self, record):
        """Attache les métadonnées SSDP sans écraser les props TCP plus fraîches."""
        if not record:
            return
        self.yeelight_id = normalize_yeelight_id(record.get("yeelight_id"))
        self.ssdp = dict(record)
        for key, value in (record.get("props") or {}).items():
            if key not in self.props or self.props[key] in (None, ""):
                self.props[key] = value

    # ---------- bas niveau ----------

    def connect(self):
        self._closed = True
        old = self._sock
        self._sock = None
        if old is not None:
            try:
                old.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                old.close()
            except OSError:
                pass
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        sock.settimeout(None)
        self._sock = sock
        self._closed = False
        t = threading.Thread(target=self._read_loop, args=(sock,), daemon=True)
        t.start()

    def close(self):
        """Fermeture volontaire : elle ne doit pas être signalée comme une panne."""
        self._closed = True
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    def add_listener(self, cb):
        self._listeners.append(cb)

    def add_disconnect_listener(self, cb):
        self._disconnect_listeners.append(cb)

    @property
    def is_connected(self):
        return not self._closed and self._sock is not None

    def _emit(self, params):
        # vieux firmwares : la notif après set_ct ne contient que {"ct": ...} sans
        # color_mode — on infère le mode depuis la valeur reçue
        if "color_mode" not in params:
            if "rgb" in params:
                params = dict(params, color_mode="2")
            elif "hue" in params:
                params = dict(params, color_mode="3")
            elif "ct" in params:
                params = dict(params, color_mode="1")
        self.props.update(params)
        for cb in list(self._listeners):
            try:
                cb(self, params)
            except Exception:
                pass

    def _pop_pending(self, rid):
        with self._lock:
            return self._pending.pop(rid, None)

    def _read_loop(self, sock):
        buf = b""
        try:
            # Le socket local évite qu'un ancien reader lise le nouveau socket
            # après une reconnexion, et permet d'ignorer ses anciens événements.
            while not self._closed and sock is self._sock:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
                while b"\r\n" in buf:
                    line, buf = buf.split(b"\r\n", 1)
                    if not line.strip():
                        continue
                    try:
                        msg = json.loads(line.decode())
                    except (ValueError, UnicodeDecodeError):
                        continue
                    pending = self._pop_pending(msg["id"]) if "id" in msg else None
                    if pending is not None:
                        ev, holder = pending
                        holder["msg"] = msg
                        ev.set()
                    elif msg.get("method") == "props":
                        self._emit(msg.get("params", {}))
        except OSError:
            pass
        finally:
            # Ne faillir que les requêtes de ce socket : une reconnexion peut
            # déjà avoir des requêtes plus récentes en cours sur le nouveau.
            with self._lock:
                pending = [(rid, ev, holder) for rid, (ev, holder) in self._pending.items()
                           if holder.get("sock", sock) is sock]
                for rid, _ev, _holder in pending:
                    self._pending.pop(rid, None)
                disconnected = not self._closed and sock is self._sock
                if disconnected:
                    self._closed = True
            for _rid, ev, holder in pending:
                holder["msg"] = {"error": {"code": "conn", "message": "connexion perdue"}}
                ev.set()
            # Une fermeture demandée par close()/connect() n'est pas une panne.
            if disconnected:
                for cb in list(self._disconnect_listeners):
                    try:
                        cb(self)
                    except Exception:
                        pass
            try:
                sock.close()
            except OSError:
                pass

    def call(self, method, params=None, timeout=None, trace=None):
        """Envoie une requête JSON-RPC et attend la réponse correspondante (par id).

        Le lock ne couvre que l'allocation de l'id et l'écriture socket : un
        worker peut ainsi attendre le limiter ou une réponse sans empêcher une
        commande plus récente de le remplacer. ``trace`` est un callback optionnel
        appelé dans le worker avec les événements out/in/error, sans Qt.
        """
        params = list(params) if params is not None else []

        def emit_trace(direction, **fields):
            if trace is None:
                return
            event = {"direction": direction, "host": self.host, "method": method}
            event.update(fields)
            try:
                trace(event)
            except Exception:
                # Le diagnostic ne doit jamais modifier le comportement réseau.
                pass

        last_err = None
        for attempt in (1, 2):
            with self._lock:
                self._id += 1
                rid = self._id
                ev = threading.Event()
                sock = self._sock
                holder = {"sock": sock}
                self._pending[rid] = (ev, holder)
                req = (json.dumps({"id": rid, "method": method, "params": params}) + "\r\n").encode()
            try:
                if sock is None:
                    raise OSError("socket fermé")
                # Chaque tentative passe par le limiter : un retry est un nouvel
                # envoi et peut donc être remplacé comme n'importe quel autre.
                cancel_check = _CALL_CANCEL_CHECK.get()
                send_lock = _CALL_SEND_LOCK.get()
                if _CALL_BACKGROUND.get():
                    allowed = self._rate_limiter.acquire(cancel_check, replace=False)
                elif cancel_check is None:
                    allowed = self._rate_limiter.acquire()
                else:
                    allowed = self._rate_limiter.acquire(cancel_check)
                # Revérifier après l'attente évite d'envoyer une vieille
                # commande après un Stop ou une nouvelle Apply.
                if allowed is False or (cancel_check is not None and not cancel_check()):
                    raise BulbError(f"{self.host}: commande annulée")
                # Le verrou par lampe ne couvre que le guard + sendall, jamais
                # le limiteur ni l'ACK. La seconde vérification sous verrou
                # empêche un ancien stop d'être écrit après un flow plus récent.
                with (send_lock or nullcontext()):
                    if cancel_check is not None and not cancel_check():
                        raise CommandSuperseded(f"{self.host}: commande annulée")
                    with self._lock:
                        if self._sock is not sock:
                            raise OSError("socket changé pendant l'attente")
                        if cancel_check is not None and not cancel_check():
                            raise CommandSuperseded(f"{self.host}: commande annulée")
                        # Les écritures restent sérialisées pour ne pas entrelacer
                        # deux trames JSON sur le socket persistant.
                        sock.sendall(req)
                emit_trace("out", id=rid, attempt=attempt,
                           payload=json.loads(req.decode("utf-8")))
            except BulbError as e:
                emit_trace("error", id=rid, attempt=attempt, error=str(e))
                self._pop_pending(rid)
                raise
            except OSError as e:
                emit_trace("error", id=rid, attempt=attempt, error=str(e))
                self._pop_pending(rid)
                last_err = e
                if attempt == 2:
                    raise BulbError(f"{self.host}: envoi impossible ({e})")
                try:
                    with self._lock:
                        # Une autre connexion a peut-être déjà reconnecté la lampe.
                        if self._sock is sock or self._sock is None:
                            self.connect()
                except OSError as e2:
                    raise BulbError(f"{self.host}: reconnexion impossible ({e2})")
                continue
            # Ne pas garder _lock pendant l'attente : les réponses sont routées
            # par id et une nouvelle commande doit pouvoir entrer dans le limiter.
            ok = ev.wait(timeout or self.timeout)
            self._pop_pending(rid)
            if not ok:
                error = f"{self.host}: timeout sur '{method}'"
                emit_trace("error", id=rid, attempt=attempt, error=error)
                raise BulbError(error)
            msg = holder.get("msg") or {}
            emit_trace("in", id=rid, attempt=attempt, payload=msg)
            if "error" in msg:
                err = msg["error"]
                emit_trace("error", id=rid, attempt=attempt, error=err)
                raise BulbError(f"{self.host}: {method} -> {err.get('message', err)}")
            return msg.get("result")
        error = f"{self.host}: échec ({last_err})"
        emit_trace("error", attempt=attempt, error=error)
        raise BulbError(error)

    # ---------- haut niveau ----------

    def get_props(self, props=None):
        props = list(props or PROPS_ALL)
        # fetch par petits paquets : les vieux firmwares timeout sur les grosses listes
        d = {}
        for i in range(0, len(props), 6):
            chunk = props[i:i + 6]
            try:
                res = self.call("get_prop", chunk)
                d.update(zip(chunk, res))
            except CommandSuperseded:
                # Ne pas laisser une ancienne lecture continuer à voler des
                # créneaux à la commande utilisateur qui l'a remplacée.
                raise
            except BulbError:
                continue
        # vieux firmwares : get_prop rapporte un color_mode peu fiable (il peut rester
        # bloqué sur une vieille valeur). Une fois le mode connu localement (notifs
        # push ou commande envoyée), on ne l'écrase pas par get_prop.
        if "color_mode" in d and "color_mode" in self.props:
            d["color_mode"] = self.props["color_mode"]
        self.props.update(d)
        return d

    def power(self, on=True, effect="smooth", duration=400):
        return self.call("set_power", ["on" if on else "off", effect, int(duration)])

    def toggle(self):
        return self.call("toggle", [])

    def bright(self, value, effect="smooth", duration=400):
        v = max(1, min(100, int(value)))
        return self.call("set_bright", [v, effect, int(duration)])

    def rgb(self, r, g=None, b=None, effect="smooth", duration=400):
        if g is None and b is None:
            if isinstance(r, str):
                r = int(r.lstrip("#").lstrip("0x"), 16)
            r, g, b = (int(r) >> 16) & 255, (int(r) >> 8) & 255, int(r) & 255
        val = (int(r) << 16) + (int(g) << 8) + int(b)
        return self.call("set_rgb", [val, effect, int(duration)])

    def hsv(self, hue, sat, effect="smooth", duration=400):
        h = int(hue) % 360
        s = max(0, min(100, int(sat)))
        return self.call("set_hsv", [h, s, effect, int(duration)])

    def ct(self, kelvin, effect="smooth", duration=400):
        k = max(1700, min(6500, int(kelvin)))
        return self.call("set_ct_abx", [k, effect, int(duration)])

    def flow(self, expression, count=0):
        """Démarre un effet 'color flow' historique via start_cf.

        Les nouveaux chemins full-state passent par :meth:`scene_flow` puis
        :meth:`start_flow` en fallback ; cette méthode reste disponible pour les
        appels explicitement legacy et les anciens harnais.
        """
        return self.call("start_cf", [int(count), 0, expression])

    def start_flow(self, expression, count=1, action=1):
        """Fallback de set_scene cf : start_cf avec la même expression.

        Contrairement à set_scene, start_cf n'allume pas une lampe éteinte ;
        l'appelant doit donc garantir l'état ON avant de l'utiliser si nécessaire.
        """
        return self.call("start_cf", [int(count), int(action), str(expression)])

    def flow_stop(self):
        return self.call("stop_cf", [])

    def scene_color(self, value, brightness, mode="rgb"):
        """Applique couleur/CT et luminosité avec une seule requête set_scene.

        set_scene allume la lampe si elle est éteinte. Les appelants doivent
        donc réserver cette méthode aux steps ON, ou gérer explicitement l'OFF
        avec un flow action=2 / set_power pour éviter un allumage parasite.
        """
        brightness = max(1, min(100, int(brightness)))
        if mode == "ct":
            params = ["ct", max(1700, min(6500, int(value))), brightness]
        else:
            params = ["color", int(value), brightness]
        return self.call("set_scene", params)

    def scene_flow(self, expression, count=1, action=1):
        """Exécute un flow natif via set_scene (une transition par step).

        L'expression suit le format Yeelight [duration, mode, value, brightness].
        action=1 conserve l'état final, action=2 éteint après le flow.
        """
        return self.call("set_scene", ["cf", int(count), int(action), str(expression)])

    def delayoff(self, minutes):
        """Extinction auto après `minutes` (0 = annule). Prop 'delayoff' = minutes restantes."""
        return self.call("set_delayoff", [int(minutes)])

    def set_name(self, name):
        return self.call("set_name", [name])


# ---------- découverte ----------

def local_ipv4s():
    ips = set()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    if not ips:
        try:
            import subprocess
            for tok in subprocess.check_output(["hostname", "-I"], text=True).split():
                if ":" not in tok:
                    ips.add(tok)
        except Exception:
            pass
    return sorted(ips)


def default_subnets():
    env = os.environ.get("YEELUME_SUBNETS")
    if env:
        return [s.strip() for s in env.split(",") if s.strip()]
    subs = []
    for ip in local_ipv4s():
        subs.append(str(ipaddress.ip_network(ip + "/24", strict=False)))
    return subs or ["192.168.1.0/24"]


def _parse_ssdp_response(data, default_port=DEFAULT_PORT):
    """Convertit une réponse Yeelight SSDP en enregistrement de discovery."""
    try:
        text = data.decode("utf-8", "replace")
    except (AttributeError, UnicodeDecodeError):
        return None
    headers = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        headers[key.strip().lower()] = value.strip()
    location = headers.get("location", "")
    try:
        parsed = urlparse(location)
        if parsed.scheme.lower() != "yeelight" or not parsed.hostname:
            return None
        port = parsed.port or default_port
    except ValueError:
        return None
    # Les en-têtes de transport ne sont pas des propriétés de la lampe.
    ignored = {"id", "location", "cache-control", "date", "ext", "server"}
    props = {k: v for k, v in headers.items() if k not in ignored}
    return {
        "host": parsed.hostname,
        "port": port,
        "yeelight_id": normalize_yeelight_id(headers.get("id")),
        "props": props,
    }


def discover_ssdp(timeout=SSDP_TIMEOUT, port=SSDP_PORT, group=SSDP_GROUP,
                  interface=None):
    """Découvre les lampes par SSDP et retourne leurs métadonnées, dont l'ID réel.

    Le multicast peut être filtré ou absent sur certaines interfaces : dans ce
    cas on retourne simplement une liste vide et le scan TCP reste utilisable.
    ``group``/``interface`` sont surtout utiles aux tests et aux machines multi-hômes.
    """
    if timeout <= 0:
        return []
    records = []
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
            if interface:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF,
                                socket.inet_aton(interface))
        except OSError:
            # Ces options sont utiles mais pas indispensables à la réception.
            pass
        sock.bind(("", 0))
        request = (
            "M-SEARCH * HTTP/1.1\r\n"
            f"HOST: {group}:{port}\r\n"
            "MAN: \"ssdp:discover\"\r\n"
            "ST: wifi_bulb\r\n\r\n"
        ).encode("ascii")
        sock.sendto(request, (group, port))
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            sock.settimeout(min(0.2, remaining))
            try:
                data, _addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            record = _parse_ssdp_response(data, default_port=port)
            if record is not None:
                records.append(record)
    except OSError:
        # Pas de route multicast, socket refusé, etc. : le TCP prend le relais.
        pass
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
    # Une lampe répond souvent plusieurs fois pendant la fenêtre d'écoute.
    by_endpoint = {(r["host"], r["port"]): r for r in records}
    return [by_endpoint[key] for key in sorted(by_endpoint)]


def scan_hosts(subnets, port=DEFAULT_PORT, timeout=1.0, workers=64):
    """Retourne les IP du (des) sous-réseau(x) qui ont le port Yeelight ouvert."""
    hosts = []
    for sub in subnets:
        net = ipaddress.ip_network(sub)
        hosts.extend(str(h) for h in net.hosts())

    def check(ip):
        for _attempt in (1, 2):   # une lampe occupée peut rater le 1er handshake
            try:
                s = socket.create_connection((ip, port), timeout=timeout)
                s.close()
                return ip
            except OSError:
                continue
        return None

    found = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        for r in ex.map(check, hosts):
            if r:
                found.append(r)
    return found


def discover(subnets="auto", port=DEFAULT_PORT, probe_timeout=2.5,
             ssdp_timeout=None):
    """Découvre les lampes en SSDP + TCP et retourne des objets ``Bulb``.

    Le SSDP fournit le vrai ``yeelight_id`` et peut signaler une lampe dont le
    port TCP est momentanément injoignable. Dans ce cas l'objet est hors ligne,
    mais ses métadonnées restent disponibles pour la réconciliation de config.
    Le scan TCP historique reste le fallback si le multicast ne répond pas.
    """
    if subnets in (None, "auto"):
        subnets = default_subnets()
    if ssdp_timeout is None:
        ssdp_timeout = SSDP_TIMEOUT
    ssdp_records = discover_ssdp(timeout=ssdp_timeout) if ssdp_timeout > 0 else []
    by_host = {}
    for record in ssdp_records:
        by_host.setdefault(record["host"], []).append(record)
    tcp_hosts = scan_hosts(subnets, port=port)
    hosts = list(dict.fromkeys(list(tcp_hosts) + [r["host"] for r in ssdp_records]))

    def probe(host):
        records = sorted(by_host.get(host, []),
                         key=lambda r: (not bool(r.get("yeelight_id")), r.get("port", port)))
        fallback = None

        def with_ssdp(b, res=None):
            if res:
                b.props.update(res)
            if records:
                b._apply_discovery(records[0])
            # Conserver les éventuelles réponses contradictoires pour que la
            # réconciliation puisse les signaler au lieu de les fusionner.
            return [b] + [Bulb.from_discovery(r, port) for r in records[1:]]

        for _attempt in (1, 2):   # retry : une lampe peut être lente à répondre
            b = None
            try:
                b = Bulb(host, port=port, timeout=probe_timeout)
                with call_background():
                    res = b.get_props(["model", "name", "fw_ver"])
                if res.get("model"):
                    if fallback is not None and fallback[0] is not b:
                        fallback[0].close()
                    return with_ssdp(b, res)
                # port ouvert mais pas de model : on garde quand même la lampe
                if fallback is None:
                    fallback = (b, res)
                else:
                    b.close()
            except CommandSuperseded:
                # Ne pas réessayer une sonde remplacée par une commande plus
                # récente. Si le port était ouvert, conserver tout de même l'hôte.
                if b is not None:
                    if fallback is None:
                        fallback = (b, {})
                    elif b is not fallback[0]:
                        b.close()
                break
            except Exception:
                if b is not None and (fallback is None or b is not fallback[0]):
                    try:
                        b.close()
                    except OSError:
                        pass
        if fallback is not None:
            b, res = fallback
            return with_ssdp(b, res)
        if records:
            return [Bulb.from_discovery(r, port) for r in records]
        return []

    bulbs = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(16, max(1, len(hosts)))) as ex:
        for found in ex.map(probe, hosts):
            bulbs.extend(found)
    return bulbs


def _discovery_record(item):
    """Normalise un Bulb ou un enregistrement SSDP pour la réconciliation."""
    if isinstance(item, dict):
        ip = item.get("ip") or item.get("host") or ""
        props = item.get("props")
        if props is None:
            props = {k: v for k, v in item.items()
                     if k not in {"ip", "host", "port", "yeelight_id"}}
        rid = item.get("yeelight_id")
        name = item.get("name") or props.get("name")
        port = item.get("port") or DEFAULT_PORT
    else:
        ip = getattr(item, "host", "")
        props = getattr(item, "props", {}) or {}
        rid = getattr(item, "yeelight_id", None)
        name = props.get("name")
        port = getattr(item, "port", DEFAULT_PORT)
    return {
        "ip": str(ip),
        "port": port,
        "name": name,
        "yeelight_id": normalize_yeelight_id(rid),
        "props": dict(props),
    }


def _merge_discovery_records(found):
    """Déduplique les réponses et isole les contradictions d'identité."""
    by_ip = {}
    for item in found:
        record = _discovery_record(item)
        if record["ip"]:
            by_ip.setdefault(record["ip"], []).append(record)
    records = []
    conflicts = []
    for ip in sorted(by_ip):
        group = by_ip[ip]
        ids = sorted({r["yeelight_id"] for r in group if r["yeelight_id"]})
        if len(ids) > 1:
            conflicts.append({
                "type": "ip", "ip": ip, "ids": ids,
                "detail": f"IP {ip}: {', '.join(ids)}",
            })
            continue
        merged = {
            "ip": ip, "port": group[0]["port"], "name": None,
            "yeelight_id": ids[0] if ids else None, "props": {},
        }
        for record in group:
            if not merged["name"] and record["name"]:
                merged["name"] = record["name"]
            for key, value in record["props"].items():
                if key not in merged["props"] or merged["props"][key] in (None, ""):
                    merged["props"][key] = value
        records.append(merged)
    by_id = {}
    for record in records:
        if record["yeelight_id"]:
            by_id.setdefault(record["yeelight_id"], []).append(record)
    conflicted_ids = set()
    for rid, group in by_id.items():
        ips = sorted({r["ip"] for r in group})
        if len(ips) > 1:
            conflicted_ids.add(rid)
            conflicts.append({
                "type": "id", "id": rid, "ips": ips,
                "detail": f"ID {rid}: {', '.join(ips)}",
            })
    return [r for r in records if r["yeelight_id"] not in conflicted_ids], conflicts


def reconcile_bulbs(cfg, found):
    """Réconcilie les lampes par ID matériel, puis par IP uniquement.

    ``bulbs[].id`` reste l'ID local utilisé par les scenes. ``yeelight_id`` est
    l'ID SSDP réel. Les noms ne servent jamais à migrer une entrée. Les entrées
    non retrouvées restent dans la config hors ligne. La fonction met à jour
    ``cfg`` et retourne les migrations/avertissements.
    """
    records, conflicts = _merge_discovery_records(found)
    existing = [dict(raw) if isinstance(raw, dict) else {"ip": str(raw)}
                for raw in cfg.get("bulbs", [])]
    for i, raw in enumerate(existing):
        # Stabiliser l'ID local avant tout changement d'IP, même si l'appelant
        # n'a pas déjà passé par normalize_config().
        raw["id"] = str(raw.get("id") or f"bulb:{raw.get('ip', i)}")
    existing_ids = [normalize_yeelight_id(raw.get("yeelight_id")) for raw in existing]
    unused = set(range(len(existing)))
    assignments = {}                 # index found -> index existing
    blocked = set()                  # found à ne pas créer/migrer automatiquement

    def name_key(value):
        return str(value or "").strip().casefold()

    # 1. L'ID matériel est la seule correspondance qui prime sur l'IP.
    for fi, record in enumerate(records):
        rid = record["yeelight_id"]
        if not rid:
            continue
        candidates = [i for i in unused if existing_ids[i] == rid]
        if len(candidates) == 1:
            i = candidates[0]
            assignments[fi] = i
            unused.remove(i)
        elif len(candidates) > 1:
            blocked.add(fi)
            conflicts.append({
                "type": "config_id", "id": rid,
                "detail": f"ID {rid} présent plusieurs fois dans la config",
            })

    # 2. Fallback IP, utile aux anciennes configs sans ID matériel.
    for fi, record in enumerate(records):
        if fi in assignments or fi in blocked:
            continue
        candidates = [i for i in unused if str(existing[i].get("ip") or "") == record["ip"]]
        if len(candidates) == 1:
            i = candidates[0]
            old_rid = existing_ids[i]
            new_rid = record["yeelight_id"]
            if old_rid and new_rid and old_rid != new_rid:
                blocked.add(fi)
                conflicts.append({
                    "type": "identity", "ip": record["ip"],
                    "old_id": old_rid, "new_id": new_rid,
                    "detail": f"IP {record['ip']}: {old_rid} ≠ {new_rid}",
                })
                continue
            assignments[fi] = i
            unused.remove(i)
        elif len(candidates) > 1:
            blocked.add(fi)
            conflicts.append({
                "type": "config_ip", "ip": record["ip"],
                "detail": f"IP {record['ip']} présente plusieurs fois dans la config",
            })

    # Une IP source dupliquée dans la config ne doit pas produire deux
    # migrations incompatibles (et donc une room ambiguë).
    source_groups = {}
    for fi, i in assignments.items():
        source_ip = str(existing[i].get("ip") or "")
        if source_ip:
            source_groups.setdefault(source_ip, []).append(fi)
    for source_ip, found_indices in source_groups.items():
        if len(found_indices) > 1:
            for fi in found_indices:
                assignments.pop(fi, None)
                blocked.add(fi)
            conflicts.append({
                "type": "source_ip", "ip": source_ip,
                "detail": f"Ancienne IP {source_ip} avec plusieurs destinations",
            })

    # Ne jamais laisser deux entrées revendiquer la même IP après une migration.
    changed = True
    while changed:
        changed = False
        assigned_existing = set(assignments.values())
        for fi, i in list(assignments.items()):
            target_ip = records[fi]["ip"]
            collision = next((j for j in range(len(existing))
                              if j not in assigned_existing
                              and str(existing[j].get("ip") or "") == target_ip), None)
            if collision is not None:
                del assignments[fi]
                blocked.add(fi)
                conflicts.append({
                    "type": "ip_collision", "ip": target_ip,
                    "detail": f"IP {target_ip} déjà attribuée à une autre entrée",
                })
                changed = True
                break

    assigned_by_existing = {i: fi for fi, i in assignments.items()}
    merged = []
    migrated = []
    ip_changes = {}
    for i, old in enumerate(existing):
        fi = assigned_by_existing.get(i)
        if fi is None:
            merged.append(old)
            continue
        record = records[fi]
        new = dict(old)
        old_ip = str(old.get("ip") or "")
        new_ip = record["ip"]
        new["ip"] = new_ip
        rid = record["yeelight_id"] or existing_ids[i]
        if rid:
            new["yeelight_id"] = rid
        else:
            new.pop("yeelight_id", None)
        if not name_key(new.get("name")):
            new["name"] = record["name"] or new_ip
        merged.append(new)
        if old_ip and old_ip != new_ip:
            if old_ip in ip_changes and ip_changes[old_ip] != new_ip:
                conflicts.append({
                    "type": "source_ip", "ip": old_ip,
                    "detail": f"Ancienne IP {old_ip} avec plusieurs destinations",
                })
            else:
                ip_changes[old_ip] = new_ip
            migrated.append((new.get("name") or new_ip, old_ip, new_ip))

    new_hosts = []
    for fi, record in enumerate(records):
        if fi in assignments or fi in blocked:
            continue
        if any(str(entry.get("ip") or "") == record["ip"] for entry in merged):
            blocked.add(fi)
            conflicts.append({
                "type": "ip_collision", "ip": record["ip"],
                "detail": f"IP {record['ip']} déjà attribuée à une autre entrée",
            })
            continue
        entry = {
            "ip": record["ip"],
            "id": new_id("bulb"),
            "name": record["name"] or record["ip"],
        }
        if record["yeelight_id"]:
            entry["yeelight_id"] = record["yeelight_id"]
        merged.append(entry)
        new_hosts.append(record["ip"])

    # Appliquer tous les changements d'IP simultanément (utile en cas d'échange).
    for room in cfg.get("rooms", []):
        room["bulbs"] = [ip_changes.get(host, host) for host in room.get("bulbs", [])]
    cfg["bulbs"] = merged

    dup_warn = []
    seen = {}
    for entry in merged:
        key = name_key(entry.get("name"))
        if not key:
            continue
        if key in seen:
            dup_warn.append((entry.get("name"), seen[key], entry.get("ip")))
        else:
            seen[key] = entry.get("ip")
    return {
        "migrated": migrated,
        "new_hosts": new_hosts,
        "dup_warn": dup_warn,
        "conflicts": conflicts,
        "found_hosts": [record["ip"] for record in records],
    }


# ---------- config ----------

def load_config():
    _migrate_legacy_config()
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        cfg = {}
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg)
    return normalize_config(merged)


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(normalize_config(cfg), f, indent=2, ensure_ascii=False)
