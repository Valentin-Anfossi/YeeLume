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
import ipaddress
import json
import os
import socket
import threading

DEFAULT_PORT = 55443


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
    "subnets": "auto",      # "auto" ou ["192.168.1.0/24", ...]
    "effect": "smooth",     # smooth | sudden
    "duration": 400,        # ms pour les transitions "smooth"
    "language": "en",       # langue de l'UI (défaut anglais si rien de choisi)
}


class BulbError(Exception):
    pass


class Bulb:
    """Une lampe Yeelight, avec socket persistant + thread de lecture."""

    def __init__(self, host, port=DEFAULT_PORT, name=None, timeout=4.0):
        self.host = host
        self.port = port
        self.name = name or host
        self.timeout = timeout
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
                    if "id" in msg and msg["id"] in self._pending:
                        ev, holder = self._pending.pop(msg["id"])
                        holder["msg"] = msg
                        ev.set()
                    elif msg.get("method") == "props":
                        self._emit(msg.get("params", {}))
        except OSError:
            pass
        finally:
            for ev, holder in self._pending.values():
                holder["msg"] = {"error": {"code": "conn", "message": "connexion perdue"}}
                ev.set()
            self._pending.clear()
            # Une fermeture demandée par close()/connect() n'est pas une panne.
            disconnected = not self._closed and sock is self._sock
            if disconnected:
                self._closed = True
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
        """Envoie une requête JSON-RPC et attend la réponse correspondante (par id)."""
        params = list(params) if params is not None else []
        last_err = None
        for attempt in (1, 2):
            with self._lock:
                self._id += 1
                rid = self._id
                ev = threading.Event()
                holder = {}
                self._pending[rid] = (ev, holder)
                req = (json.dumps({"id": rid, "method": method, "params": params}) + "\r\n").encode()
                try:
                    sock = self._sock
                    if sock is None:
                        raise OSError("socket fermé")
                    sock.sendall(req)
                except OSError as e:
                    self._pending.pop(rid, None)
                    last_err = e
                    if attempt == 2:
                        raise BulbError(f"{self.host}: envoi impossible ({e})")
                    try:
                        self.connect()  # tente une reconnexion puis réessaie
                    except OSError as e2:
                        raise BulbError(f"{self.host}: reconnexion impossible ({e2})")
                    continue
                ok = ev.wait(timeout or self.timeout)
                if not ok:
                    self._pending.pop(rid, None)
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
            try:
                b = Bulb(host, port=port, timeout=probe_timeout)
                res = b.get_props(["model", "name", "fw_ver"])
                if res.get("model"):
                    b.props.update(res)
                    return b
                # port ouvert mais pas de model : on garde quand même la lampe
                if fallback is None:
                    fallback = (b, res)
                else:
                    b.close()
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
    return merged


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
