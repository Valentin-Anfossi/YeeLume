"""Test headless du câblage UI Android (main.py Kivy) contre le mock Yeelight.

Vérifie sans écran : construction des écrans, refresh de la liste, clic sur la
pastille (toggle on/off), clic sur la carte (ouverture de la lightcard).
Lancer avec SDL_VIDEODRIVER=dummy.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, "..", "android_poc"))
sys.path.insert(0, HERE)

os.environ["KIVY_NO_ARGS"] = "1"
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import yeelume
yeelume.CONFIG_PATH = os.path.join(HERE, "yl-mock-config.json")

import mock_yeelume
mock_yeelume.serve_all()
time.sleep(0.3)

import main
from controller import BulbController

# --- construit l'app sans lancer la boucle Kivy ---
app = main.YeeLumeApp()
root = app.build()

# scan synchrone contre le mock
app.ctrl.scan(subnets=["127.0.0.0/29"])
t0 = time.time()
while len(app.ctrl.list_cards()) < 3 and time.time() - t0 < 10:
    time.sleep(0.1)
app.tab = 'lights'
app.main_scr.refresh_ui()
cards = app.main_scr.list_box.children
print("cards:", len(cards))
assert len(cards) == 3, len(cards)

# --- clic sur la pastille de la 1ère carte -> toggle power ---
card0 = cards[-1]  # children inversés
host = card0.host
dot = [c for c in card0.children if isinstance(c, main.DotButton)][0]
body = [c for c in card0.children if not isinstance(c, main.DotButton)][0]
before = app.ctrl.card(host)["power"]
dot.on_release_cb()
t0 = time.time()
while app.ctrl.card(host)["power"] == before and time.time() - t0 < 5:
    time.sleep(0.1)
after = app.ctrl.card(host)["power"]
print(f"dot toggle {host}: {before} -> {after}")
assert after != before

# vérif côté mock (état réel de la lampe)
b = yeelume.Bulb(host)
real = b.get_props(["power"])["power"]
print("état réel lampe:", real)
assert (real == "on") == after

# --- clic sur le corps de la carte -> écran detail ---
body.dispatch("on_release")
time.sleep(0.2)
print("écran courant:", app.sm.current)
assert app.sm.current == "detail"
assert app.detail_scr.host == host

# --- retour ---
app.go("main")
assert app.sm.current == "main"

# --- all on / all off ---
app.ctrl.all_on()
t0 = time.time()
while not all(c["power"] for c in app.ctrl.list_cards() if c["online"]) and time.time() - t0 < 8:
    time.sleep(0.1)
print("all_on ->", [(c["host"], c["power"]) for c in app.ctrl.list_cards()])
app.ctrl.all_off()
t0 = time.time()
while any(c["power"] for c in app.ctrl.list_cards() if c["online"]) and time.time() - t0 < 8:
    time.sleep(0.1)
print("all_off ->", [(c["host"], c["power"]) for c in app.ctrl.list_cards()])
assert not any(c["power"] for c in app.ctrl.list_cards() if c["online"])

print("ANDROID UI HARNESS: ALL PASSED")
