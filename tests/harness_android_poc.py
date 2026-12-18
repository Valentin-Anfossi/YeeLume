"""Test headless du cœur du POC Android (controller.py) contre le mock Yeelight.
Aucune dépendance Kivy : on importe seulement controller (pur Python)."""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, "..", "android_poc"))
sys.path.insert(0, HERE)

import yeelight
yeelight.CONFIG_PATH = os.path.join(HERE, "yl-mock-config.json")

import mock_yeelight
mock_yeelight.serve_all()
time.sleep(0.3)

from controller import BulbController

changes = []
ctrl = BulbController(on_change=lambda *a: changes.append(1))

# scan contre le mock (subnets = loopback pour le test)
ctrl.scan(subnets=["127.0.0.0/29"])
t0 = time.time()
while not changes and time.time() - t0 < 10:
    time.sleep(0.1)
rows = ctrl.list_bulbs()
print("scan ->", [(h, n, p, b) for h, n, p, b in rows])
assert len(rows) == 3, rows

# toggle off la première lampe
host = rows[0][0]
changes.clear()
assert ctrl.set_power(host, False) is True
t0 = time.time()
while not changes and time.time() - t0 < 5:
    time.sleep(0.1)
rows = {h: (p, b) for h, n, p, b in ctrl.list_bulbs()}
print("after set_power off:", host, rows[host])
assert rows[host][0] is False, rows

# luminosité
changes.clear()
assert ctrl.set_bright(host, 42) is True
t0 = time.time()
while not changes and time.time() - t0 < 5:
    time.sleep(0.1)
rows = {h: (p, b) for h, n, p, b in ctrl.list_bulbs()}
print("after set_bright 42:", host, rows[host])
assert rows[host][1] == 42, rows

# la config a persisté les lampes trouvées
import json
cfg = json.load(open(yeelight.CONFIG_PATH))
assert len(cfg["bulbs"]) >= 3
print("config persistée:", [b["ip"] for b in cfg["bulbs"]])
print("ANDROID POC CONTROLLER: ALL PASSED")
