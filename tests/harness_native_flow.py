"""Tests des steps Timed optimisées par set_scene/flow, sans réseau réel."""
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


def test_bulb_request_shapes():
    bulb = yeelume.Bulb.__new__(yeelume.Bulb)
    requests = []
    bulb.call = lambda method, params: requests.append((method, params)) or ["ok"]
    bulb.scene_color(0xFF0000, 42)
    bulb.scene_color(4000, 80, mode="ct")
    bulb.scene_flow("400, 1, 16711680, 42", count=1, action=1)
    bulb.start_flow("400, 1, 16711680, 42", count=1, action=1)
    assert requests == [
        ("set_scene", ["color", 0xFF0000, 42]),
        ("set_scene", ["ct", 4000, 80]),
        ("set_scene", ["cf", 1, 1, "400, 1, 16711680, 42"]),
        ("start_cf", [1, 1, "400, 1, 16711680, 42"]),
    ], requests
    print("PASS set_scene request shapes")


class FakeBulb:
    host = "fake-native-flow"
    is_connected = True

    def __init__(self):
        self.props = {"power": "off", "bright": "100", "color_mode": "2",
                      "rgb": "16711680", "ct": "4000", "model": "color"}
        self.calls = []
        self.errors = {}
        self.lock = threading.Lock()
        self.flow_stop_gate = None
        self.flow_stop_started = None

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
        if self.flow_stop_started is not None:
            self.flow_stop_started.set()
        if self.flow_stop_gate is not None:
            assert self.flow_stop_gate.wait(3), "flow stop gate timed out"

    def names(self):
        with self.lock:
            return [call[0] for call in self.calls]

    def clear_calls(self):
        with self.lock:
            self.calls.clear()


app = QCoreApplication([])
tmp = tempfile.TemporaryDirectory(prefix="yl-native-flow-")
yeelume.CONFIG_DIR = tmp.name
yeelume.CONFIG_PATH = os.path.join(tmp.name, "config.json")
yeelume.save_config({"bulbs": [], "rooms": [], "scenes": [],
                     "effect": "smooth", "duration": 400})
backend = yq.Backend()
backend._ui_timer.stop()
backend._notify_timer.stop()
fake = FakeBulb()
backend.model.set_rows([{"host": fake.host, "id": "local-native",
                         "yeelight_id": "0x1", "name": "Fake native",
                         "bulb": fake, "snap": None}])
scene = {"id": "native-scene", "preset": {}}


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


def run_state(state, generation, effect="smooth", transition=400, native=True):
    done = threading.Event()
    result = []
    with backend._scene_lock:
        backend._scene_owners[fake.host] = scene["id"]
        backend._scene_tokens[fake.host] = generation
    backend._send_scene_state(0, scene, generation, state=state,
                              effect=effect, transition=transition,
                              on_done=lambda ok: (result.append(ok), done.set()),
                              use_native_flow=native)
    assert wait_for(done.is_set), "scene command did not finish"
    drain()
    return result[0]


def rgb_step(on=True):
    return {"id": "step", "on": on, "brightness": 42, "delay": 1000,
            "color": {"mode": "rgb", "value": "#FF0000"}}


def reset_run():
    with backend._scene_lock:
        backend._scene_owners.clear()
        backend._scene_tokens.clear()
        backend._manual_tokens.clear()
        backend._pending_commands.clear()
        backend._scene_flow_active.clear()
    backend._unsupported.clear()
    fake.errors.clear()
    fake.flow_stop_gate = None
    fake.flow_stop_started = None
    fake.props.update({"power": "off", "bright": "100", "color_mode": "2",
                       "rgb": "16711680", "ct": "4000", "model": "color"})
    fake.clear_calls()


try:
    test_bulb_request_shapes()

    reset_run()
    assert run_state(rgb_step(), 1) is True
    assert fake.names() == ["scene_flow"], fake.calls
    assert fake.calls[0][1] == ("400, 1, 16711680, 42", 1, 1), fake.calls
    with backend._scene_lock:
        active = backend._scene_flow_active.get(fake.host)
        assert active is not None and active["expires"] is not None, active
    print("PASS smooth ON step uses one native flow request")

    reset_run()
    ct_step = rgb_step()
    ct_step["color"] = {"mode": "ct", "value": 4000}
    assert run_state(ct_step, 2, effect="sudden") is True
    assert fake.names() == ["scene_color"], fake.calls
    assert fake.calls[0][1] == (4000, 42, "ct"), fake.calls
    print("PASS sudden ON step uses one set_scene color/CT request")

    reset_run()
    assert run_state(rgb_step(on=False), 3) is True
    assert fake.names() == ["bright", "rgb", "power"], fake.calls
    assert fake.calls[-1][1][0] is False
    print("PASS OFF step keeps the no-flash legacy command path")

    reset_run()
    fake.props["power"] = "on"
    assert run_state(rgb_step(on=False), 30) is True
    assert fake.names() == ["scene_flow"], fake.calls
    assert fake.calls[0][1][2] == 2, fake.calls
    print("PASS smooth OFF from ON uses one native flow with action=2")

    reset_run()
    fake.props["power"] = "on"
    assert run_state(rgb_step(on=False), 31, effect="sudden") is True
    assert fake.names() == ["bright", "rgb", "power"], fake.calls
    print("PASS sudden OFF keeps the exact legacy power-off path")

    reset_run()
    fake.errors["scene_flow"] = yeelume.BulbError("method not supported")
    assert run_state(rgb_step(), 4) is True
    # ON depuis OFF : start_cf exige un power ON explicite avant le fallback.
    assert fake.names() == ["scene_flow", "power", "start_flow"], fake.calls
    assert (fake.host, "scene_flow") in backend._unsupported
    fake.errors.clear()
    fake.clear_calls()
    assert run_state(rgb_step(), 5) is True
    # Le flow précédent est encore dans sa durée : le stop est bien conservé.
    assert fake.names() == ["flow_stop", "start_flow"], fake.calls
    print("PASS unsupported set_scene falls back to start_cf, then reuses it")

    for generation, message in ((60, "Method not found"), (61, "invalid params")):
        reset_run()
        fake.errors["scene_flow"] = yeelume.BulbError(message)
        assert run_state(rgb_step(), generation) is True
        assert fake.names() == ["scene_flow", "power", "start_flow"], fake.calls
    print("PASS method-not-found and invalid-params firmware errors fall back to start_cf")

    reset_run()
    fake.errors["scene_color"] = yeelume.BulbError("method not supported")
    assert run_state(rgb_step(), 70, effect="sudden") is True
    assert fake.names() == ["scene_color", "power", "bright", "rgb"], fake.calls
    fake.errors.clear()
    fake.clear_calls()
    assert run_state(rgb_step(), 71, effect="sudden") is True
    assert fake.names() == ["power", "bright", "rgb"], fake.calls
    print("PASS sudden scene caches scene_color refusal instead of retrying it")

    reset_run()
    fake.errors["scene_flow"] = yeelume.BulbError("client quota exceeded")
    assert run_state(rgb_step(), 6) is False
    assert fake.names() == ["scene_flow"], fake.calls
    print("PASS quota error does not trigger a fallback command burst")

    reset_run()
    fake.errors["scene_flow"] = yeelume.BulbError("commande annulée")
    assert run_state(rgb_step(), 62) is False
    assert fake.names() == ["scene_flow"], fake.calls
    with backend._scene_lock:
        assert fake.host not in backend._scene_flow_active
    print("PASS pre-send cancellation leaves no phantom active flow")

    reset_run()
    assert run_state(rgb_step(), 7, transition=5000) is True
    fake.clear_calls()
    backend.setPower(0, False)
    assert wait_for(lambda: "scene_flow" in fake.names()), fake.calls
    assert fake.names()[:2] == ["flow_stop", "scene_flow"], fake.calls
    assert fake.calls[1][1][2] == 2, fake.calls
    print("PASS manual full-state command stops an active native flow first")

    reset_run()
    with backend._scene_lock:
        backend._scene_owners[fake.host] = scene["id"]
        backend._scene_tokens[fake.host] = 8
    serial = backend._mark_scene_flow_active(fake, 8, 5000)
    assert serial > 0
    assert backend.stopScene(scene["id"]) is True
    assert wait_for(lambda: "flow_stop" in fake.names()), fake.calls
    print("PASS Stop schedules stop_cf for an active native flow")

    reset_run()
    fake.flow_stop_gate = threading.Event()
    fake.flow_stop_started = threading.Event()
    serial = backend._mark_scene_flow_active(fake, 50, 5000)
    backend._set_scene_flow_expiry(fake, serial, 5000)
    backend._invalidate_scene_flow(fake.host, True)
    assert wait_for(fake.flow_stop_started.is_set), "old stop did not start"
    done = threading.Event()
    result = []
    with backend._scene_lock:
        backend._scene_owners[fake.host] = scene["id"]
        backend._scene_tokens[fake.host] = 51
    backend._send_scene_state(0, scene, 51, state=rgb_step(), effect="smooth",
                              transition=400,
                              on_done=lambda ok: (result.append(ok), done.set()),
                              use_native_flow=True)
    time.sleep(0.1)
    drain()
    assert "scene_flow" not in fake.names(), fake.calls
    fake.flow_stop_gate.set()
    assert wait_for(done.is_set), "new flow did not finish"
    assert result == [True], result
    assert fake.names() == ["flow_stop", "scene_flow"], fake.calls
    print("PASS old stop and new native flow are serialized per lamp")

    reset_run()
    old_serial = backend._mark_scene_flow_active(fake, 52, 5000)
    backend._set_scene_flow_expiry(fake, old_serial, 5000)
    with backend._scene_lock:
        old_state = backend._scene_flow_active[fake.host]
    new_serial = backend._mark_scene_flow_active(fake, 53, 5000)
    backend._set_scene_flow_expiry(fake, new_serial, 5000)
    backend._stop_scene_flow_worker(old_state)
    assert fake.names() == [], fake.calls
    with backend._scene_lock:
        assert backend._scene_flow_active[fake.host]["serial"] == new_serial
    backend._stop_scene_flow_if_needed(fake, current=lambda: False)
    assert fake.names() == [], fake.calls
    backend._stop_scene_flow_if_needed(fake)
    assert fake.names() == ["flow_stop"], fake.calls
    print("PASS scheduled or stale workers cannot stop a newer flow")

    reset_run()
    serial = backend._mark_scene_flow_active(fake, 9, 1)
    backend._set_scene_flow_expiry(fake, serial, 1)
    time.sleep(0.08)
    backend.setPower(0, False)
    assert wait_for(lambda: "power" in fake.names()), fake.calls
    assert "flow_stop" not in fake.names(), fake.calls
    print("PASS expired flow does not add a stop request")

    # Intégration du coordinateur : delay > transition, donc aucun stop entre
    # les steps et exactement une requête native par step.
    reset_run()
    yeelume.save_config({"bulbs": [], "rooms": [], "scenes": [],
                         "effect": "smooth", "duration": 100})
    yq.STEP_DELAY_MIN_MS = 1
    native_scene = {
        "id": "native-scene", "mode": "timed",
        "steps": [
            {"id": "a", "on": True, "brightness": 42, "delay": 150,
             "color": {"mode": "rgb", "value": "#FF0000"}},
            {"id": "b", "on": True, "brightness": 43, "delay": 150,
             "color": {"mode": "rgb", "value": "#00FF00"}},
        ],
        "playback": {"end_mode": "hold"},
    }
    stop = threading.Event()
    with backend._scene_lock:
        backend._scene_owners[fake.host] = native_scene["id"]
        backend._scene_tokens[fake.host] = 40
        backend._step_stops[fake.host] = stop
    started = time.monotonic()
    thread = threading.Thread(target=backend._run_steps,
                              args=(fake.host, native_scene, 40, stop), daemon=True)
    thread.start()
    assert wait_for(lambda: not thread.is_alive(), 4), "native runtime did not finish"
    thread.join(0.2)
    drain()
    elapsed = time.monotonic() - started
    assert fake.names() == ["scene_flow", "scene_flow"], fake.calls
    assert elapsed >= 0.25, elapsed
    print("PASS coordinator emits one native flow per step with no extra stop")
finally:
    backend._pool.shutdown(wait=True)
    tmp.cleanup()

print("ALL NATIVE FLOW TESTS PASSED")
