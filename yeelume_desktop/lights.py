"""Manual light command construction and execution."""

from yeelume import BulbError, CommandSuperseded

from .constants import FLOW_DISCO
from .colors import STRIP_CT_OFFSET_K as _STRIP_CT_OFFSET_K
from .colors import kelvin_to_rgb
from .utils import int_or as _int_or



class LightController:
    """Build light commands while the Backend retains dispatch and arbitration."""

    STRIP_CT_OFFSET_K = _STRIP_CT_OFFSET_K

    def __init__(
        self,
        *,
        model,
        row_bulb,
        translate,
        dispatch,
        effect_setting,
        duration_setting,
        set_support,
        unsupported,
        scene_lock,
        scene_flow_active,
        mark_scene_flow_active,
        restore_previous_scene_flow,
        set_scene_flow_expiry,
        set_scene_flow_continuous,
        stop_scene_flow_if_needed,
    ):
        self.model = model
        self._row_bulb = row_bulb
        self._tr = translate
        self._send = dispatch
        self._effect_setting = effect_setting
        self._duration_setting = duration_setting
        self._set_support = set_support
        self._unsupported = unsupported
        self._scene_lock = scene_lock
        self._scene_flow_active = scene_flow_active
        self._mark_scene_flow_active = mark_scene_flow_active
        self._restore_previous_scene_flow = restore_previous_scene_flow
        self._set_scene_flow_expiry = set_scene_flow_expiry
        self._set_scene_flow_continuous = set_scene_flow_continuous
        self._stop_scene_flow_if_needed = stop_scene_flow_if_needed
        self._kelvin_to_rgb = kelvin_to_rgb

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

    def setPower(self, row, on):
        rec, b = self._row_bulb(row)
        if not b:
            return False
        return self._send_light_state(
            row, {"on": bool(on)},
            self._tr("power_on" if on else "power_off", name=rec["name"]),
            reclick_key="power")

    def togglePower(self, row):
        rec, b = self._row_bulb(row)
        if not b:
            return False
        new_on = b.props.get("power") != "on"
        return self._send_light_state(
            row, {"on": new_on}, self._tr("toggle", name=rec["name"]),
            reclick_key="power")

    def setBrightness(self, row, v):
        rec, b = self._row_bulb(row)
        if not b:
            return False
        return self._send_light_state(
            row, {"brightness": v},
            self._tr("bright_set", name=rec["name"], v=v))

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

    def allOn(self):
        for i in range(self.model.rowCount()):
            self.setPower(i, True)

    def allOff(self):
        for i in range(self.model.rowCount()):
            self.setPower(i, False)

    def allBrightness(self, v):
        for i in range(self.model.rowCount()):
            self.setBrightness(i, v)

    def allColor(self, hexstr):
        for i in range(self.model.rowCount()):
            self.setColor(i, hexstr)
