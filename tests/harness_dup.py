"""Test détection de doublons / migration d'IP au scan.
Scénario : une entrée obsolète 127.0.0.9 (offline) a le même nom que la lampe
réellement trouvée sur 127.0.0.1 → le scan doit migrer l'IP, pas créer de doublon.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

tmpcfg = tempfile.mktemp(suffix=".json")
cfg = json.load(open(os.path.join(HERE, "yl-mock-config.json")))
# entrée fantôme : ancienne IP de la lampe "Bureau" (maintenant sur 127.0.0.1)
cfg["bulbs"] = [{"ip": "127.0.0.9", "name": "Bureau"}] + cfg["bulbs"][1:]
cfg["rooms"][0]["bulbs"] = ["127.0.0.9" if h == "127.0.0.1" else h for h in cfg["rooms"][0]["bulbs"]]
json.dump(cfg, open(tmpcfg, "w"))

import yeelight
yeelight.CONFIG_PATH = tmpcfg
import mock_yeelight
mock_yeelight.serve_all()
time.sleep(0.3)

# donne le nom d'appareil "Bureau" à la lampe mock 127.0.0.1
b0 = yeelight.Bulb("127.0.0.1", timeout=3)
b0.set_name("Bureau")
b0.close()

from PySide6.QtWidgets import QApplication
app = QApplication([])
import yeelight_qml
b = yeelight_qml.Backend()
status = []
b.statusMessage.connect(lambda m: status.append(m))

b.discover()
t0 = time.time()
while time.time() - t0 < 15:
    app.processEvents()
    cfg_now = json.load(open(tmpcfg))
    ips = [x["ip"] for x in cfg_now["bulbs"]]
    if "127.0.0.1" in ips and "127.0.0.9" not in ips:
        break
    time.sleep(0.2)

t0 = time.time()
while time.time() - t0 < 3:
    app.processEvents(); time.sleep(0.1)

cfg_now = json.load(open(tmpcfg))
ips = [x["ip"] for x in cfg_now["bulbs"]]
print("bulbs après scan:", ips)
print("room bulbs:", cfg_now["rooms"][0]["bulbs"])
print("status:", [m for m in status if "etrouv" in m or "found again" in m or "migrated" in m.lower() or "💡" in m])
assert "127.0.0.9" not in ips, ips
assert "127.0.0.1" in ips, ips
assert "127.0.0.9" not in cfg_now["rooms"][0]["bulbs"]
assert "127.0.0.1" in cfg_now["rooms"][0]["bulbs"]
assert any("💡" in m for m in status), status
print("DUP/MIGRATION: PASSED")
