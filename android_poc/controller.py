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
