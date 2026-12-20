"""Tests mockés du full-state manuel et du fallback set_scene -> start_cf."""
import os
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["YEELUME_COMMAND_INTERVAL_SECONDS"] = "0"

import yeelume
from PySide6.QtCore import QCoreApplication
import yeelume_qml as yq


class FakeBulb:
    host = "fake-full-state"
    is_connected = True

    def __init__(self):
        self.calls = []
        self.errors = {}
        self.lock = threading.Lock()
        self.reset_props()

    def reset_props(self):
        self.props = {"power": "off", "bright": "100", "color_mode": "2",
                      "rgb": "16711680", "ct": "4000", "model": "color"}

    def record(self, name, *args):
        with self.lock:
            self.calls.append((name, args))
        error = self.errors.get(name)
        if error is not None:
            raise error

    def power(self, on, effect, duration):
        self.record("power", on, effect, duration)

    def bright(self, value, effect, duration):
        self.record("bright", value, effect, duration)

    def rgb(self, value, effect=None, duration=None):
        self.record("rgb", value, effect, duration)

    def ct(self, value, effect, duration):
        self.record("ct", value, effect, duration)

    def scene_color(self, value, brightness, mode="rgb"):
        self.record("scene_color", value, brightness, mode)

    def scene_flow(self, expression, count=1, action=1):
        self.record("scene_flow", expression, count, action)

    def start_flow(self, expression, count=1, action=1):
        self.record("start_flow", expression, count, action)

    def flow_stop(self):
        self.record("flow_stop")

    def names(self):
        with self.lock:
            return [call[0] for call in self.calls]

    def clear_calls(self):
        with self.lock:
            self.calls.clear()


app = QCoreApplication([])
tmp = tempfile.TemporaryDirectory(prefix="yl-full-state-")
yeelume.CONFIG_DIR = tmp.name
yeelume.CONFIG_PATH = os.path.join(tmp.name, "config.json")
yeelume.save_config({"bulbs": [], "rooms": [], "scenes": [],
                     "effect": "smooth", "duration": 400})
backend = yq.Backend()
backend._ui_timer.stop()
backend._notify_timer.stop()
fake = FakeBulb()
backend.model.set_rows([{"host": fake.host, "id": "local-full-state",
                         "yeelight_id": "0x1", "name": "Fake full state",
                         "bulb": fake, "snap": None}])


def drain():
    app.processEvents()
    backend._drain_notify_q()


def wait_for(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        drain()
        if predicate():
            return True
        time.sleep(0.002)
    return False


def reset(power="off", mode="2", model="color"):
    # Chaque cas attend la fin du worker précédent avant de réutiliser le fake.
    wait_for(lambda: not backend._pending_command_active(fake.host))
    with backend._scene_lock:
        backend._scene_owners.clear()
        backend._scene_tokens.clear()
        backend._manual_tokens.clear()
        backend._pending_commands.clear()
        backend._scene_flow_active.clear()
    backend._unsupported.clear()
    backend._supported.clear()
    fake.errors.clear()
    fake.clear_calls()
    fake.reset_props()
    fake.props.update({"power": power, "color_mode": mode, "model": model})


def finish(expected_calls):
    assert wait_for(lambda: len(fake.calls) >= expected_calls), fake.calls
    # Laisse le worker exécuter son done/rollback avant le cas suivant.
    time.sleep(0.02)
    drain()


try:
    # CT par défaut : une seule requête contient power (action), CT et brightness.
    reset()
    assert backend.setLightState(0, True, 45, "ct", 4000)
    finish(1)
    assert fake.names() == ["scene_flow"], fake.calls
    assert fake.calls[0][1] == ("400, 2, 4000, 45", 1, 1), fake.calls
    assert fake.props["power"] == "on" and fake.props["bright"] == "45"
    assert fake.props["ct"] == "4000" and fake.props["color_mode"] == "1"
    assert fake.props["rgb"] == "16711680"       # dernier RGB conservé
    with backend._scene_lock:
        active = backend._scene_flow_active.get(fake.host)
        assert active is not None and active["source"] == "manual", active
        assert active["expires"] is not None, active
    print("PASS manual CT full-state uses one tracked set_scene cf request")

    # Le mode RGB utilise la valeur RGB et conserve le CT pour le toggle suivant.
    reset(power="on")
    assert backend.setLightState(0, True, 63, "rgb", 0x00FF00)
    finish(1)
    assert fake.calls[0][1] == ("400, 1, 65280, 63", 1, 1), fake.calls
    assert fake.props["rgb"] == "65280" and fake.props["ct"] == "4000"
    print("PASS manual RGB full-state preserves the other mode value")

    # Les anciens slots (rooms/boutons globaux) passent aussi par le full-state.
    reset(power="on", mode="1")
    assert backend.setBrightness(0, 55)
    finish(1)
    assert fake.names() == ["scene_flow"], fake.calls
    assert fake.calls[0][1][0] == "400, 2, 4000, 55", fake.calls
    print("PASS legacy slots also send the complete displayed state")

    # Refus de set_scene : fallback start_cf, avec ON explicite si nécessaire.
    reset()
    fake.errors["scene_flow"] = yeelume.BulbError("method not supported")
    assert backend.setLightState(0, True, 42, "rgb", 0xFF0000)
    finish(3)
    assert fake.names() == ["scene_flow", "power", "start_flow"], fake.calls
    assert fake.calls[1][1][0] is True
    assert fake.calls[2][1] == ("400, 1, 16711680, 42", 1, 1), fake.calls
    print("PASS set_scene refusal falls back to start_cf with explicit ON")

    # Quota : aucune seconde requête et rollback optimiste conservé.
    reset(power="on")
    fake.errors["scene_flow"] = yeelume.BulbError("client quota exceeded")
    assert backend.setBrightness(0, 55)
    finish(1)
    time.sleep(0.02)
    drain()
    assert fake.names() == ["scene_flow"], fake.calls
    assert fake.props["bright"] == "100", fake.props
    print("PASS quota error never triggers a fallback burst")

    # Si les deux méthodes sont refusées, le legacy envoie tout l'état.
    reset(power="on")
    fake.errors["scene_flow"] = yeelume.BulbError("method not supported")
    fake.errors["start_flow"] = yeelume.BulbError("method not supported")
    assert backend.setBrightness(0, 55)
    finish(5)
    assert fake.names() == ["scene_flow", "start_flow", "power", "bright", "rgb"], fake.calls
    assert fake.calls[-1][1][0] == 16711680, fake.calls
    print("PASS double refusal uses the full-state legacy sequence")

    # OFF depuis ON peut utiliser action=2 ; OFF déjà OFF reste sans flash.
    reset(power="on")
    assert backend.setPower(0, False)
    finish(1)
    assert fake.names() == ["scene_flow"], fake.calls
    assert fake.calls[0][1][2] == 2, fake.calls
    reset(power="off")
    assert backend.setPower(0, False)
    finish(3)
    assert fake.names() == ["bright", "rgb", "power"], fake.calls
    assert fake.calls[-1][1][0] is False
    print("PASS OFF uses action=2 only from ON and never flashes an OFF lamp")

    # Sudden conserve son chemin direct set_scene color/CT avec brightness.
    reset(power="on")
    yeelume.save_config({"bulbs": [], "rooms": [], "scenes": [],
                         "effect": "sudden", "duration": 400})
    assert backend.setLightState(0, True, 37, "ct", 3500)
    finish(1)
    assert fake.names() == ["scene_color"], fake.calls
    assert fake.calls[0][1] == (3500, 37, "ct"), fake.calls
    yeelume.save_config({"bulbs": [], "rooms": [], "scenes": [],
                         "effect": "smooth", "duration": 400})
    print("PASS sudden keeps direct set_scene color/CT with brightness")

    # Strip CT : emission RGB avec le décalage +1000 K, état local CT conservé.
    reset(model="strip6")
    assert backend.setLightState(0, True, 80, "ct", 2700)
    finish(1)
    expression = fake.calls[0][1][0]
    assert expression.startswith("400, 1, "), expression
    assert fake.props["color_mode"] == "1" and fake.props["ct"] == "2700"
    print("PASS strip CT full-state keeps RGB emulation and +1000K offset")

    # Un flow manuel doit être stoppé avant une commande legacy/sudden.
    reset(power="on")
    assert backend.setBrightness(0, 55)
    finish(1)
    with backend._scene_lock:
        old_serial = backend._scene_flow_active[fake.host]["serial"]
    yeelume.save_config({"bulbs": [], "rooms": [], "scenes": [],
                         "effect": "sudden", "duration": 400})
    assert backend.setPower(0, False)
    finish(5)
    assert fake.names() == ["scene_flow", "flow_stop", "bright", "rgb", "power"], fake.calls
    with backend._scene_lock:
        assert fake.host not in backend._scene_flow_active
    print("PASS manual flow is tracked and stopped before sudden OFF legacy")

    # Une annulation avant envoi restaure le tracking du flow précédent.
    reset(power="on")
    yeelume.save_config({"bulbs": [], "rooms": [], "scenes": [],
                         "effect": "smooth", "duration": 5000})
    assert backend.setBrightness(0, 55)
    finish(1)
    with backend._scene_lock:
        old_serial = backend._scene_flow_active[fake.host]["serial"]
    fake.errors["scene_flow"] = yeelume.CommandSuperseded()
    assert backend.setBrightness(0, 56)
    finish(2)
    with backend._scene_lock:
        restored = backend._scene_flow_active.get(fake.host)
        assert restored is not None and restored["serial"] == old_serial, restored
    print("PASS pre-send cancellation restores the previous manual flow serial")

    # Les Preset utilisent le même chemin natif que les steps Timed.
    reset(power="on")
    yeelume.save_config({"bulbs": [], "rooms": [], "scenes": [],
                         "effect": "smooth", "duration": 400})
    preset = {"id": "preset-full", "name": "Preset full", "mode": "preset",
              "target": {"type": "light", "id": "local-full-state"},
              "preset": {"on": True, "brightness": 33,
                         "color": {"mode": "ct", "value": 3200}}}
    yeelume.save_config({"bulbs": [], "rooms": [], "scenes": [preset],
                         "effect": "smooth", "duration": 400})
    assert backend.applyScene("preset-full")
    finish(1)
    assert fake.names() == ["scene_flow"], fake.calls
    assert fake.calls[0][1][0] == "400, 2, 3200, 33", fake.calls
    print("PASS Preset scenes use the same native full-state path")

    # Le bouton Flow garde son expression continue mais change de méthode.
    reset(power="on")
    assert backend.setFlow(0, True)
    finish(1)
    assert fake.names() == ["scene_flow"], fake.calls
    assert fake.calls[0][1][1:] == (0, 0), fake.calls
    with backend._scene_lock:
        continuous = backend._scene_flow_active.get(fake.host)
        assert continuous is not None and continuous["expires"] is None, continuous
        assert continuous["source"] == "manual", continuous
    assert backend.setFlow(0, False)
    finish(2)
    assert fake.names() == ["scene_flow", "flow_stop"], fake.calls
    with backend._scene_lock:
        assert fake.host not in backend._scene_flow_active
    print("PASS continuous Flow uses set_scene cf, stays tracked, then stops once")
finally:
    backend._pool.shutdown(wait=True)
    tmp.cleanup()

print("ALL FULL STATE TESTS PASSED")
