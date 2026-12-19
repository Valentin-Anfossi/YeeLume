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
from contextlib import contextmanager
import contextvars
import ipaddress
import json
import os
import socket
import threading
import time
import uuid

DEFAULT_PORT = 55443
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
    "bulbs": [],            # [{"ip": "192.168.1.40", "name": "Chambre"}]
    "rooms": [],            # [{"name": "Salon", "bulbs": ["192.168.1.40", ...]}]
    "scenes": [],           # [{"name": "New scene", ...}] — future actions de scene
    "subnets": "auto",      # "auto" ou ["192.168.1.0/24", ...]
    "effect": "smooth",     # smooth | sudden
    "duration": 400,        # ms pour les transitions "smooth"
    "language": "en",       # langue de l'UI (défaut anglais si rien de choisi)
}


SCENE_VERSION = 2


def new_id(prefix):
    """Identifiant opaque pour une scene, une room ou une lampe."""
    return f"{prefix}_{uuid.uuid4().hex}"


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
    """Normalise une scene sans supprimer les champs des modes futurs."""
    rooms = rooms or []
    bulbs = bulbs or []
    s = dict(scene) if isinstance(scene, dict) else {}
    name = str(s.get("name") or "New scene").strip() or "New scene"
    s["name"] = name
    s["id"] = str(s.get("id") or f"scene:{name}")
    version = _config_int(s.get("version"), SCENE_VERSION)
    s["mode"] = str(s.get("mode") or "simple")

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
            if target_id in (bulb.get("id"), bulb.get("ip")):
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

    raw_simple = s.get("simple")
    simple = dict(raw_simple) if isinstance(raw_simple, dict) else {}
    simple["on"] = _config_bool(simple.get("on"), True)
    simple["color"] = _normalize_color(simple.get("color"))
    simple["brightness"] = max(1, min(100, _config_int(simple.get("brightness"), 100)))
    s["simple"] = simple

    # Timeline v2 : une seule piste, des états clés en millisecondes. Les IDs
    # par défaut sont déterministes pour ne pas réécrire la config à chaque load.
    raw_timeline = s.get("timeline")
    if not isinstance(raw_timeline, dict):
        raw_timeline = s.get("timed") if isinstance(s.get("timed"), dict) else {}
    timeline = dict(raw_timeline)
    duration = max(100, min(3600000, _config_int(timeline.get("duration"), 5000)))
    timeline["duration"] = duration
    raw_frames = timeline.get("keyframes", timeline.get("frames"))
    if not isinstance(raw_frames, (list, tuple)) or not raw_frames:
        raw_frames = [
            {"time": 0, "on": simple["on"], "brightness": simple["brightness"],
             "color": simple["color"]},
            {"time": duration, "on": simple["on"], "brightness": simple["brightness"],
             "color": simple["color"]},
        ]
    frames = []
    used_frame_ids = set()
    for i, raw in enumerate(raw_frames):
        frame = dict(raw) if isinstance(raw, dict) else {}
        default_time = round(duration * i / max(1, len(raw_frames) - 1))
        frame_id = str(frame.get("id") or f"{s['id']}:kf:{i}")
        if frame_id in used_frame_ids:
            frame_id = f"{frame_id}:{i}"
        used_frame_ids.add(frame_id)
        frame["id"] = frame_id
        frame["time"] = max(0, min(duration, _config_int(frame.get("time"), default_time)))
        frame["on"] = _config_bool(frame.get("on"), simple["on"])
        frame["brightness"] = max(1, min(100, _config_int(frame.get("brightness"), simple["brightness"])))
        frame["color"] = _normalize_color(frame.get("color") or simple["color"])
        frames.append(frame)
    frames.sort(key=lambda frame: frame["time"])
    timeline["keyframes"] = frames
    s["timeline"] = timeline

    raw_playback = s.get("playback")
    playback = dict(raw_playback) if isinstance(raw_playback, dict) else {}
    playback["on_manual"] = playback.get("on_manual", "stop")
    legacy_repeat = _config_bool(playback.get("repeat"), False)
    if playback.get("end_mode") not in ("hold", "repeat", "pingpong"):
        playback["end_mode"] = "repeat" if legacy_repeat else "hold"
    # Ancien champ conservé comme miroir pour les configs v1.
    playback["repeat"] = playback["end_mode"] == "repeat"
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
def call_cancellation(check):
    """Contexte worker : annule un appel si `check()` devient faux."""
    token = _CALL_CANCEL_CHECK.set(check)
    try:
        yield
    finally:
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
                 rate_limiter=None):
        self.host = host
        self.port = port
        self.name = name or host
        self.timeout = timeout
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

    def call(self, method, params=None, timeout=None):
        """Envoie une requête JSON-RPC et attend la réponse correspondante (par id).

        Le lock ne couvre que l'allocation de l'id et l'écriture socket : un
        worker peut ainsi attendre le limiter ou une réponse sans empêcher une
        commande plus récente de le remplacer.
        """
        params = list(params) if params is not None else []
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
                if _CALL_BACKGROUND.get():
                    allowed = self._rate_limiter.acquire(cancel_check, replace=False)
                elif cancel_check is None:
                    allowed = self._rate_limiter.acquire()
                else:
                    allowed = self._rate_limiter.acquire(cancel_check)
                # Revérifier après l'attente évite d'envoyer une vieille
                # keyframe après un Stop ou une nouvelle Apply.
                if allowed is False or (cancel_check is not None and not cancel_check()):
                    raise BulbError(f"{self.host}: commande annulée")
                with self._lock:
                    if self._sock is not sock:
                        raise OSError("socket changé pendant l'attente")
                    if cancel_check is not None and not cancel_check():
                        raise BulbError(f"{self.host}: commande annulée")
                    # Les écritures restent sérialisées pour ne pas entrelacer
                    # deux trames JSON sur le socket persistant.
                    sock.sendall(req)
            except BulbError:
                self._pop_pending(rid)
                raise
            except OSError as e:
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
                raise BulbError(f"{self.host}: timeout sur '{method}'")
            msg = holder.get("msg") or {}
            if "error" in msg:
                err = msg["error"]
                raise BulbError(f"{self.host}: {method} -> {err.get('message', err)}")
            return msg.get("result")
        raise BulbError(f"{self.host}: échec ({last_err})")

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
        """Démarre un effet 'color flow'. expression ex: '1000, 2, 5700, 100, 1000, 2, 16711680, 100'"""
        return self.call("start_cf", [int(count), 0, expression])

    def flow_stop(self):
        return self.call("stop_cf", [])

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


def discover(subnets="auto", port=DEFAULT_PORT, probe_timeout=2.5):
    """Scanne le LAN et retourne une liste de Bulb.
    Règle "no exception" : tout hôte dont le port Yeelight (55443) est ouvert
    est une Yeelight (port spécifique au contrôle LAN) -> on la garde MÊME si la
    sonde get_prop ne répond pas (lampe lente/occupée) ; ses props seront remplies
    par le refresh. Les sondes sont parallélisées (sinon une lampe lente fait
    rater tout le scan)."""
    if subnets in (None, "auto"):
        subnets = default_subnets()
    hosts = scan_hosts(subnets, port=port)

    def probe(host):
        fallback = None
        for _attempt in (1, 2):   # retry : une lampe peut être lente à répondre
            b = None
            try:
                b = Bulb(host, port=port, timeout=probe_timeout)
                with call_background():
                    res = b.get_props(["model", "name", "fw_ver"])
                if res.get("model"):
                    b.props.update(res)
                    return b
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
                pass
        if fallback is not None:
            b, res = fallback
            b.props.update(res)
            return b
        return None

    bulbs = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(16, max(1, len(hosts)))) as ex:
        for b in ex.map(probe, hosts):
            if b is not None:
                bulbs.append(b)
    return bulbs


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
