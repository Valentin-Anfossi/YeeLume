"""Cœur logique du POC Android — pur Python, aucune dépendance UI/Kivy.

Réutilise la lib YeeLume telle quelle (yeelume.py) : discovery, état, on/off.
La UI (main.py Kivy) s'abonne via on_change() et appelle ces méthodes.
Testable headless : voir tests/harness_android_poc.py.
"""
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yeelume
from yeelume import Bulb, discover, load_config, save_config


class BulbController:
    def __init__(self, on_change=None):
        self.on_change = on_change or (lambda *a: None)
        self.bulbs = {}        # host -> {"bulb": Bulb|None, "name": str, "props": dict}
        self._lock = threading.Lock()

    # ---- scan ----
    def scan(self, subnets="auto"):
        """Découvre les lampes du LAN ; fusionne avec la config (offline gardées)."""
        if subnets in (None, "auto"):
            # sur émulateur (NAT 10.0.2.x) ou si env absent : sous-réseaux de la config
            subnets = load_config().get("subnets") or "auto"
        def work():
            found = discover(subnets)
            with self._lock:
                for b in found:
                    self.bulbs[b.host] = {"bulb": b, "name": b.props.get("name") or b.host,
                                          "props": dict(b.props)}
                known = {s["ip"]: s for s in load_config().get("bulbs", [])}
                for host, spec in known.items():
                    if host not in self.bulbs:
                        self.bulbs[host] = {"bulb": None, "name": spec.get("name") or host, "props": {}}
                # persiste les nouvelles
                cfg = load_config()
                cfg["bulbs"] = [{"ip": h, "name": v["name"]} for h, v in self.bulbs.items()]
                save_config(cfg)
            self.on_change()
        threading.Thread(target=work, daemon=True).start()

    # ---- état ----
    def list_bulbs(self):
        with self._lock:
            return [(h, v["name"], v["props"].get("power") == "on",
                     int(v["props"].get("bright") or 0)) for h, v in self.bulbs.items()]

    def refresh(self, host):
        with self._lock:
            rec = self.bulbs.get(host)
        if rec and rec["bulb"] is not None:
            def work():
                try:
                    rec["bulb"].get_props(yeelume.PROPS_STATE)
                    with self._lock:
                        rec["props"] = dict(rec["bulb"].props)
                except Exception:
                    pass
                self.on_change()
            threading.Thread(target=work, daemon=True).start()

    # ---- actions ----
    def set_power(self, host, on):
        with self._lock:
            rec = self.bulbs.get(host)
        b = rec and rec["bulb"]
        if b is None:
            return False
        def work():
            try:
                b.power(on, "smooth", 400)
                with self._lock:
                    rec["props"] = dict(b.props)
            except Exception:
                pass
            self.on_change()
        threading.Thread(target=work, daemon=True).start()
        return True

    def set_bright(self, host, value):
        with self._lock:
            rec = self.bulbs.get(host)
        b = rec and rec["bulb"]
        if b is None:
            return False
        def work():
            try:
                b.bright(value, "smooth", 400)
                with self._lock:
                    rec["props"] = dict(b.props)
            except Exception:
                pass
            self.on_change()
        threading.Thread(target=work, daemon=True).start()
        return True

    def toggle_power(self, host):
        with self._lock:
            rec = self.bulbs.get(host)
            on = not (rec and rec["props"].get("power") == "on")
        return self.set_power(host, on)

    def all_on(self):
        for host in self.online_hosts():
            self.set_power(host, True)

    def all_off(self):
        for host in self.online_hosts():
            self.set_power(host, False)

    def set_color(self, host, hexstr):
        with self._lock:
            rec = self.bulbs.get(host)
        b = rec and rec["bulb"]
        if b is None:
            return False
        try:
            val = int(str(hexstr).lstrip("#"), 16)
        except ValueError:
            return False
        def work():
            try:
                b.rgb(val, "smooth", 400)
                with self._lock:
                    rec["props"].update({"rgb": str(val), "color_mode": "2"})
            except Exception:
                pass
            self.on_change()
        threading.Thread(target=work, daemon=True).start()
        return True

    def set_ct(self, host, kelvin):
        """CT natif, ou émulation RGB pour les strips (offset +1000 K)."""
        with self._lock:
            rec = self.bulbs.get(host)
        b = rec and rec["bulb"]
        if b is None:
            return False
        model = str(rec["props"].get("model") or "")
        if model.startswith("strip"):
            r, g, bl = yeelume.kelvin_to_rgb(kelvin + yeelume.STRIP_CT_OFFSET_K)
            val = (r << 16) | (g << 8) | bl
            def call():
                b.rgb(val, "smooth", 400)
            def local():
                rec["props"].update({"ct": str(kelvin), "color_mode": "1", "rgb": str(val)})
        else:
            def call():
                b.ct(kelvin, "smooth", 400)
            def local():
                rec["props"].update({"ct": str(kelvin), "color_mode": "1"})
        def work():
            try:
                call()
                with self._lock:
                    local()
            except Exception:
                pass
            self.on_change()
        threading.Thread(target=work, daemon=True).start()
        return True

    def rename(self, host, name):
        name = (name or "").strip()
        if not name:
            return False
        with self._lock:
            rec = self.bulbs.get(host)
        b = rec and rec["bulb"]
        if b is None:
            return False
        def work():
            try:
                b.set_name(name)
            except Exception:
                pass
            with self._lock:
                rec["name"] = name
                rec["props"]["name"] = name
            cfg = load_config()
            for spec in cfg.get("bulbs", []):
                if spec.get("ip") == host:
                    spec["name"] = name
            save_config(cfg)
            self.on_change()
        threading.Thread(target=work, daemon=True).start()
        return True

    # ---- vue ----
    def online_hosts(self):
        with self._lock:
            return [h for h, v in self.bulbs.items() if v["bulb"] is not None]

    def list_cards(self):
        """Lignes pour la liste principale : dicts complets (online, power, bright, hex…)."""
        with self._lock:
            cards = []
            for h, v in self.bulbs.items():
                p = v["props"]
                online = v["bulb"] is not None
                rgb = p.get("rgb")
                hexc = f"#{int(rgb):06X}" if rgb not in (None, "") else "#FFFFFF"
                cards.append({
                    "host": h, "name": v["name"], "online": online,
                    "power": p.get("power") == "on",
                    "bright": int(p.get("bright") or 0),
                    "hex": hexc, "ct": int(p.get("ct") or 0),
                    "color_mode": p.get("color_mode"), "model": p.get("model") or "",
                })
            return cards

    def card(self, host):
        with self._lock:
            v = self.bulbs.get(host)
            if not v:
                return None
            p = v["props"]
            rgb = p.get("rgb")
            return {
                "host": host, "name": v["name"], "online": v["bulb"] is not None,
                "power": p.get("power") == "on",
                "bright": int(p.get("bright") or 0),
                "hex": f"#{int(rgb):06X}" if rgb not in (None, "") else "#FFFFFF",
                "ct": int(p.get("ct") or 0), "color_mode": p.get("color_mode"),
                "model": p.get("model") or "",
            }
