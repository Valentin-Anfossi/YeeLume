"""Scene execution, native state dispatch and timed step coordinators."""

import copy
import threading

from yeelume import (
    BulbError,
    CommandSuperseded,
    STEP_DELAY_MAX_MS,
    STEP_DELAY_MIN_MS,
    load_config,
)

from .constants import SUPPORTED_EFFECTS
from .colors import STRIP_CT_OFFSET_K as _STRIP_CT_OFFSET_K
from .colors import kelvin_to_rgb



class SceneRunner:
    """Execute scenes using the shared CommandArbiter and LightController."""

    STRIP_CT_OFFSET_K = _STRIP_CT_OFFSET_K

    def __init__(
        self,
        *,
        model,
        notify_q,
        translate,
        row_bulb,
        dispatch,
        effect_setting,
        duration_setting,
        set_support,
        unsupported,
        scenes,
        lights,
        arbiter,
    ):
        self.model = model
        self._notify_q = notify_q
        self._tr = translate
        self._row_bulb = row_bulb
        self._send = dispatch
        self._effect_setting = effect_setting
        self._duration_setting = duration_setting
        self._set_support = set_support
        self._unsupported = unsupported
        self.scenes = scenes
        self.lights = lights
        self._scene_lock = arbiter._scene_lock
        self._scene_owners = arbiter._scene_owners
        self._scene_tokens = arbiter._scene_tokens
        self._manual_tokens = arbiter._manual_tokens
        self._step_stops = arbiter._step_stops
        self._scene_generation = 0
        self._invalidate_scene_flow = arbiter._invalidate_scene_flow
        self._notify_scene_runtime = arbiter._notify_scene_runtime
        self._clear_pending_command = arbiter._clear_pending_command
        self._clear_scene_flow_active = arbiter._clear_scene_flow_active
        self._flow_lock = arbiter._flow_lock
        self._mark_scene_flow_active = arbiter._mark_scene_flow_active
        self._scene_command_current = arbiter._scene_command_current
        self._set_scene_flow_expiry = arbiter._set_scene_flow_expiry
        self._kelvin_to_rgb = kelvin_to_rgb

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
                    method = self.lights._flow_with_fallback(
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
