"""Repro live : allers-retours rapides via le controller Android (comme sur l'émulateur)
puis comparaison avec l'état réel de la lampe (get_props).
Lancer depuis la racine du repo, lampes réelles atteintes."""
import sys
import time
import os

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, "..", "android_poc"))

import yeelume
from controller import BulbController

HOST = "192.168.1.40"

ctrl = BulbController()
ctrl.scan(subnets=["192.168.1.0/24"])
t0 = time.time()
while not ctrl.list_cards() and time.time() - t0 < 15:
    time.sleep(0.2)
print("scan ->", [(c["host"], c["name"], c["power"]) for c in ctrl.list_cards()])

# état réel de départ
def raw_get(host, props):
    """get_prop one-shot en raw socket (indépendant des connexions persistantes)."""
    import socket, json
    s = socket.create_connection((host, 55443), timeout=3)
    s.settimeout(3)
    req = (json.dumps({"id": 1, "method": "get_prop", "params": props}) + "\r\n").encode()
    s.sendall(req)
    line = s.recv(4096).decode().strip()
    s.close()
    msg = json.loads(line.split("\r\n")[0])
    return dict(zip(props, msg.get("result", [])))

def real_state():
    for _ in range(3):
        try:
            d = raw_get(HOST, ["power", "bright"])
            if "power" in d:
                return d
        except Exception:
            pass
        time.sleep(0.5)
    return {}


real0 = raw_get(HOST, ["power", "bright"])
print("réel avant:", real0, " UI:", ctrl.card(HOST)["power"], ctrl.card(HOST)["bright"])

# 6 allers-retours rapides sur le toggle (comme des taps rapides)
for i in range(6):
    ctrl.toggle_power(HOST)
    time.sleep(0.05)
time.sleep(3)  # laisser les notifs arriver

real = real_state()
card = ctrl.card(HOST)
print(f"après 6 toggles rapides: réel={real['power']} UI={card['power']}")
print("MATCH" if (real["power"] == "on") == card["power"] else "MISMATCH !!")

# plusieurs tours on/off + luminosité, comparaison réel vs UI à chaque étape
ok = True
for i in range(4):
    on = (i % 2 == 0)
    bright = 20 + i * 20
    ctrl.set_power(HOST, on)
    time.sleep(1.2)
    if on:  # set_bright n'est pris en compte par le firmware que lampe allumée
        ctrl.set_bright(HOST, bright)
        time.sleep(1.2)
    r = real_state()
    c = ctrl.card(HOST)
    match = (r.get("power") == ("on" if c["power"] else "off"))
    if on:  # bright ne se lit que si la lampe est allumée
        match = match and int(r.get("bright", -1)) == c["bright"]
    ok = ok and match
    print(f"tour {i}: on={on} bright={bright} -> réel={r} UI=(power={c['power']}, bright={c['bright']}) {'MATCH' if match else 'MISMATCH !!'}")
print("LIVE SYNC:", "ALL MATCH" if ok else "MISMATCH FOUND")
