"""Shared manual/scene command arbitration and native flow tracking."""

import threading
import time

from yeelume import BulbError, CommandSuperseded, call_cancellation


class CommandArbiter:
    """Own command generations, pending commands and per-lamp flow locks."""

    def __init__(self, *, model, pool, notify_q, confirm_timeout):
        self.model = model
        self._pool = pool
        self._notify_q = notify_q
        self._confirm_timeout = confirm_timeout
        self._scene_lock = threading.RLock()
        self._scene_owners = {}
        self._scene_tokens = {}
        self._manual_tokens = {}
        self._manual_generation = 0
        self._pending_commands = {}
        self._step_stops = {}
        self._scene_flow_active = {}
        self._scene_flow_locks = {}
        self._scene_flow_serial = 0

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
                    "deadline": now + self._confirm_timeout(),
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
