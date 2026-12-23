"""Yeelight JSON-RPC protocol, persistent bulbs and command rate limiting."""

from contextlib import contextmanager, nullcontext
import contextvars
import json
import os
import socket
import threading
import time

from .identity import normalize_yeelight_id


DEFAULT_PORT = 55443

PROPS_ALL = ["power", "bright", "color_mode", "ct", "rgb", "hue", "sat", "name", "model", "fw_ver"]
PROPS_STATE = ["power", "bright", "color_mode", "ct", "rgb", "hue", "sat", "name"]

# Une commande par seconde et par lampe (60/min), pas une enveloppe à consommer.
# 0 désactive l'attente, uniquement pour les tests ou un usage explicitement configuré.
try:
    COMMAND_INTERVAL_SECONDS = max(0.0, float(os.environ.get(
        "YEELUME_COMMAND_INTERVAL_SECONDS", "1")))
except ValueError:
    COMMAND_INTERVAL_SECONDS = 1.0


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
