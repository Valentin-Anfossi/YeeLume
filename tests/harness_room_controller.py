#!/usr/bin/env python3
"""Tests unitaires du RoomController et de ses wrappers Backend."""

import os
import queue
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TMP = tempfile.TemporaryDirectory(prefix="yl-room-controller-")
os.environ["YEELUME_CONFIG_DIR"] = TMP.name
os.environ["YEELUME_COMMAND_INTERVAL_SECONDS"] = "0"

import yeelume
from yeelume_desktop.rooms import RoomController

yeelume.CONFIG_DIR = TMP.name
yeelume.CONFIG_PATH = os.path.join(TMP.name, "config.json")


class FakeModel:
    def __init__(self):
        self.rows = [{"host": "127.0.0.1"}, {"host": "127.0.0.2"}, {"host": "127.0.0.3"}]

    def find_row(self, host):
        for index, row in enumerate(self.rows):
            if row["host"] == host:
                return index
        return -1


class FakeLights:
    def __init__(self):
        self.calls = []

    def setPower(self, row, on):
        self.calls.append(("setPower", row, on))

    def setBrightness(self, row, value):
        self.calls.append(("setBrightness", row, value))

    def setColor(self, row, value):
        self.calls.append(("setColor", row, value))

    def setCt(self, row, value):
        self.calls.append(("setCt", row, value))

    def setFlow(self, row, on):
        self.calls.append(("setFlow", row, on))


def translate(key, **kwargs):
    return key


yeelume.save_config({"bulbs": [], "rooms": [], "scenes": []})
model = FakeModel()
lights = FakeLights()
notifications = queue.Queue()
controller = RoomController(
    model=model, notify_q=notifications, translate=translate, lights=lights
)

controller.createRoom("Salon", "🛋️", ["127.0.0.1", "127.0.0.2"])
assert len(controller.rooms()) == 1
assert controller.rooms()[0]["id"].startswith("room_")
controller.createRoom("Salon", "🛋️", [])
assert len(controller.rooms()) == 1, "duplicate room was accepted"
assert notifications.queue[-1] == ("status", "room_exists")
print("PASS create and duplicate room")

controller.updateRoom("Salon", "Maison", "🌙", ["127.0.0.1", "127.0.0.2"])
room = controller.rooms()[0]
assert room["name"] == "Maison" and room["emoji"] == "🌙" and room["count"] == 2

for method, args, expected in [
    ("roomSetPower", (True,), "setPower"),
    ("roomSetBrightness", (42,), "setBrightness"),
    ("roomSetColor", ("#AABBCC",), "setColor"),
    ("roomSetCt", (3200,), "setCt"),
    ("roomSetFlow", (True,), "setFlow"),
]:
    lights.calls.clear()
    getattr(controller, method)("Maison", *args)
    assert [call[0] for call in lights.calls] == [expected, expected], lights.calls
    assert [call[1] for call in lights.calls] == [0, 1], lights.calls
print("PASS update and room-wide commands")

controller.updateRoom("Missing", "New room", "⭐", ["127.0.0.3"])
assert {room["name"] for room in controller.rooms()} == {"Maison", "New room"}
controller.deleteRoom("Maison")
assert [room["name"] for room in controller.rooms()] == ["New room"]
print("PASS upsert and delete room")

# Vérifie les wrappers publics du Backend avec le même contrôleur.
from PySide6.QtCore import QCoreApplication
import yeelume_qml as yq

app = QCoreApplication([])
yeelume.save_config({"bulbs": [], "rooms": [], "scenes": []})
backend = yq.Backend()
backend._ui_timer.stop()
backend._notify_timer.stop()
backend.model.set_rows([
    {"host": "127.0.0.1", "id": "local-1", "name": "One", "bulb": None, "snap": None},
    {"host": "127.0.0.2", "id": "local-2", "name": "Two", "bulb": None, "snap": None},
])
backend.room_controller._lights = lights
backend.createRoom("Backend room", "🚪", ["127.0.0.1"])
assert backend.rooms()[0]["name"] == "Backend room"
lights.calls.clear()
backend.roomSetPower("Backend room", True)
assert lights.calls == [("setPower", 0, True)], lights.calls
backend.deleteRoom("Backend room")
assert backend.rooms() == []
backend._pool.shutdown(wait=False)
print("PASS Backend room wrappers")

print("ALL ROOM CONTROLLER TESTS PASSED")
