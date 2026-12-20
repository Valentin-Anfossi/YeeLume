"""Tests de l'anti-reclick power et de son timeout, sans réseau réel."""
import os
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import yeelume
from PySide6.QtCore import QCoreApplication
import yeelume_qml as yq


class FakeBulb:
    def __init__(self, host):
        self.host = host
        self.props = {
            "power": "off", "bright": "100", "color_mode": "2",
            "ct": "4000", "rgb": "16711680", "hue": "0", "sat": "100",
            "name": "Fake", "model": "color", "fw_ver": "1",
            "flowing": "0", "delayoff": "0",
        }
        self.is_connected = True
        self.calls = []
        self.gates = []
        self.errors = []

    def _record(self, name, *args):
        index = len(self.calls)
        self.calls.append((name,) + args)
        if index < len(self.gates) and self.gates[index] is not None:
            self.gates[index].wait(2)
        if index < len(self.errors) and self.errors[index] is not None:
            raise self.errors[index]
        return ["ok"]

    def power(self, on, effect, duration):
        return self._record("power", on)

    def bright(self, value, effect, duration):
        return self._record("bright", value)

    def rgb(self, value, effect=None, duration=None):
        return self._record("rgb", value)

    def ct(self, value, effect, duration):
        return self._record("ct", value)

    def scene_color(self, value, brightness, mode="rgb"):
        return self._record("scene_color", value, brightness, mode)

    def scene_flow(self, expression, count=1, action=1):
        return self._record("scene_flow", expression, count, action)

    def start_flow(self, expression, count=1, action=1):
        return self._record("start_flow", expression, count, action)

    def flow_stop(self):
        return self._record("flow_stop")

    def names(self):
        return [call[0] for call in self.calls]


app = QCoreApplication([])
tmp = tempfile.TemporaryDirectory(prefix="yl-pending-")
yeelume.CONFIG_DIR = tmp.name
yeelume.CONFIG_PATH = os.path.join(tmp.name, "config.json")
yeelume.save_config({"bulbs": [], "rooms": [], "scenes": []})
backend = yq.Backend()
backend._ui_timer.stop()
backend._notify_timer.stop()
all_gates = []


def install_bulb(fake):
    backend.model.set_rows([{
        "host": fake.host, "id": "local-" + fake.host,
        "yeelight_id": "0x1", "name": "Fake", "bulb": fake, "snap": None,
    }])


def pump_for(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        backend._drain_notify_q()
        time.sleep(0.005)


def pump_until(predicate, timeout=2):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        backend._drain_notify_q()
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("condition non atteinte")


def pending():
    return backend.bulbInfo(0)["pending"]


try:
    assert yq.COMMAND_CONFIRM_TIMEOUT_S == 5.0

    # Un reclick power est refusé pendant la confirmation, sans changer l'optimiste.
    fake = FakeBulb("fake-1")
    gate = threading.Event()
    all_gates.append(gate)
    fake.gates = [gate]
    install_bulb(fake)
    backend.setPower(0, True)
    assert pending()
    assert fake.props["power"] == "on"
    pump_until(lambda: len(fake.calls) == 1)
    assert fake.names() == ["scene_flow"], fake.calls
    backend.setPower(0, False)
    pump_for(0.05)
    assert len(fake.calls) == 1
    assert fake.props["power"] == "on"
    gate.set()
    pump_until(lambda: not pending())
    assert len(fake.calls) == 1
    print("PASS power reclick is blocked until confirmation")

    # Le slot full-state utilisé par le switch de la card conserve ce guard.
    fake = FakeBulb("fake-card-power")
    gate = threading.Event()
    all_gates.append(gate)
    fake.gates = [gate]
    install_bulb(fake)
    assert backend.setLightState(0, True, 100, "rgb", 0xFF0000, True)
    assert pending()
    pump_until(lambda: len(fake.calls) == 1)
    assert backend.setLightState(0, False, 100, "rgb", 0xFF0000, True) is False
    pump_for(0.05)
    assert len(fake.calls) == 1 and fake.props["power"] == "on"
    gate.set()
    pump_until(lambda: not pending())
    print("PASS light-card full-state power slot keeps the reclick guard")

    # Une erreur débloque et conserve le rollback optimiste existant.
    fake = FakeBulb("fake-2")
    fake.errors = [yeelume.BulbError("mock failure")]
    install_bulb(fake)
    backend.setPower(0, True)
    pump_until(lambda: not pending() and len(fake.calls) == 1)
    assert fake.props["power"] == "off"
    print("PASS error releases pending and rolls back optimistic state")

    # Le timeout libère l'anti-reclick, et une ancienne réponse ne libère pas
    # la nouvelle génération qui a été envoyée après ce timeout.
    yq.COMMAND_CONFIRM_TIMEOUT_S = 0.15
    fake = FakeBulb("fake-3")
    first_gate = threading.Event()
    second_gate = threading.Event()
    all_gates.extend([first_gate, second_gate])
    fake.gates = [first_gate, second_gate]
    install_bulb(fake)
    backend.setPower(0, True)
    assert pending()
    pump_for(0.25)
    assert not pending()
    backend.setPower(0, False)
    assert pending()
    pump_until(lambda: len(fake.calls) == 2)
    first_gate.set()
    pump_for(0.05)
    assert pending(), "l'ancienne réponse a débloqué la nouvelle commande"
    second_gate.set()
    pump_until(lambda: not pending())
    assert len(fake.calls) == 2
    print("PASS timeout releases reclick guard and stale confirmation cannot clear new pending")

    # L'anti-reclick power ne bloque pas les autres contrôles.
    fake = FakeBulb("fake-5")
    gate = threading.Event()
    all_gates.append(gate)
    fake.gates = [gate]
    install_bulb(fake)
    backend.setPower(0, True)
    pump_until(lambda: len(fake.calls) == 1)
    assert pending()
    backend.setBrightness(0, 50)
    pump_until(lambda: len(fake.calls) == 2)
    assert fake.names() == ["scene_flow", "scene_flow"], fake.calls
    assert fake.calls[1][1].endswith(", 50"), fake.calls
    assert fake.props["bright"] == "50"
    assert not pending(), "une autre commande doit superseder l'ancien anti-reclick"
    gate.set()
    pump_for(0.05)
    print("PASS other controls remain usable during power pending")

    # L'anti-reclick est par lampe : une autre lampe reste commandable.
    yq.COMMAND_CONFIRM_TIMEOUT_S = 5.0
    first = FakeBulb("fake-4a")
    second = FakeBulb("fake-4b")
    gate = threading.Event()
    all_gates.append(gate)
    first.gates = [gate]
    backend.model.set_rows([
        {"host": first.host, "id": "local-a", "yeelight_id": "0xa",
         "name": "A", "bulb": first, "snap": None},
        {"host": second.host, "id": "local-b", "yeelight_id": "0xb",
         "name": "B", "bulb": second, "snap": None},
    ])
    backend.setPower(0, True)
    backend.setPower(1, True)
    pump_until(lambda: len(second.calls) == 1 and not backend.bulbInfo(1)["pending"])
    assert backend.bulbInfo(0)["pending"]
    gate.set()
    pump_until(lambda: not backend.bulbInfo(0)["pending"])
    print("PASS reclick guard is independent per lamp")
finally:
    for gate in all_gates:
        gate.set()
    backend._pool.shutdown(wait=True)
    tmp.cleanup()

print("ALL PENDING TESTS PASSED")
