"""Tests des scenes Preset/Timed à steps, sans réseau réel."""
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
import yeelume_desktop.scene_runner as scene_runner_module


def test_normalization():
    legacy = {
        "id": "legacy", "name": "Legacy", "version": 2, "mode": "simple",
        "simple": {"on": False, "brightness": 42,
                   "color": {"mode": "ct", "value": 3000}},
        "timeline": {"duration": 5000, "keyframes": [{"time": 0}, {"time": 5000}]},
        "playback": {"end_mode": "pingpong"},
    }
    scene = yeelume.normalize_scene(legacy)
    assert scene["mode"] == "preset" and scene["version"] == 3
    assert scene["preset"]["on"] is False
    assert scene["preset"]["brightness"] == 42
    assert scene["preset"]["color"] == {"mode": "ct", "value": 3000}
    assert scene["steps"] == [] and "timeline" not in scene and "simple" not in scene
    assert scene["playback"]["end_mode"] == "hold"

    timed = yeelume.normalize_scene({
        "id": "timed", "name": "Timed", "mode": "timed",
        "steps": [{"id": "low", "delay": 1}, {"id": "high", "delay": 999999},
                  {"id": "default", "delay": "invalid"}],
        "playback": {"end_mode": "repeat"},
    })
    assert [step["delay"] for step in timed["steps"]] == [1000, 60000, 1000]
    assert timed["playback"]["end_mode"] == "repeat"
    assert timed["playback"]["repeat"] is True
    assert yeelume.normalize_scene({
        "mode": "timed", "timeline": {"keyframes": [{"time": 0}]},
    })["steps"] == []
    print("PASS normalization Preset, empty legacy steps and delay bounds")


class FakeBulb:
    host = "fake-steps"
    is_connected = True

    def __init__(self):
        self.props = {"power": "off", "bright": "100", "color_mode": "2",
                      "rgb": "16711680", "ct": "4000", "model": "color"}


app = QCoreApplication([])
tmp = tempfile.TemporaryDirectory(prefix="yl-steps-")
yeelume.CONFIG_DIR = tmp.name
yeelume.CONFIG_PATH = os.path.join(tmp.name, "config.json")
yeelume.save_config({"bulbs": [], "rooms": [], "scenes": []})
backend = yq.Backend()
backend._ui_timer.stop()
backend._notify_timer.stop()
fake = FakeBulb()
backend.model.set_rows([{"host": fake.host, "id": "local-steps",
                         "yeelight_id": "0x1", "name": "Fake",
                         "bulb": fake, "snap": None}])


def drain():
    app.processEvents()
    backend._drain_notify_q()


def run_scene(scene, generation, stop_after=None):
    host = fake.host
    stop = threading.Event()
    with backend._scene_lock:
        old_stop = backend._step_stops.pop(host, None)
        backend._scene_owners[host] = scene["id"]
        backend._scene_tokens[host] = generation
        backend._step_stops[host] = stop
    if old_stop is not None:
        old_stop.set()
    events = []

    def fake_send(row, scene_arg, generation_arg, state=None, on_done=None, **kwargs):
        events.append((state["id"], time.monotonic()))
        if on_done is not None:
            on_done(True)
        if stop_after is not None and len(events) >= stop_after:
            stop.set()

    backend.scene_runner._send_scene_state = fake_send
    started = time.monotonic()
    thread = threading.Thread(target=backend._run_steps,
                              args=(host, scene, generation, stop), daemon=True)
    thread.start()
    deadline = started + 3
    while time.monotonic() < deadline:
        drain()
        if not thread.is_alive() and backend._notify_q.qsize() == 0:
            break
        time.sleep(0.001)
    thread.join(0.1)
    drain()
    assert not thread.is_alive(), "runtime did not finish"
    finished = time.monotonic()
    since_last = finished - events[-1][1] if events else 0
    return events, finished - started, since_last


try:
    test_normalization()

    created_index = backend.createScene()
    created = backend.scenes()[created_index]
    assert created["mode"] == "preset" and created["steps"] == []
    assert backend.newStepId() != backend.newStepId()
    print("PASS new scenes default to Preset and step IDs are unique")

    # Les constantes sont raccourcies uniquement pour ce test hors réseau.
    scene_runner_module.STEP_DELAY_MIN_MS = 1
    hold_scene = {
        "id": "hold", "mode": "timed",
        "steps": [{"id": "a", "delay": 30}, {"id": "b", "delay": 40}],
        "playback": {"end_mode": "hold"},
    }
    events, elapsed, since_last = run_scene(hold_scene, 1)
    assert [event[0] for event in events] == ["a", "b"], events
    assert events[1][1] - events[0][1] >= 0.020, events
    assert since_last >= 0.025, (events, elapsed, since_last)
    print("PASS Hold executes steps in order and waits after the last step")

    repeat_scene = {
        "id": "repeat", "mode": "timed",
        "steps": [{"id": "a", "delay": 15}, {"id": "b", "delay": 15}],
        "playback": {"end_mode": "repeat"},
    }
    events, _, _ = run_scene(repeat_scene, 2, stop_after=4)
    assert [event[0] for event in events] == ["a", "b", "a", "b"], events
    assert events[2][1] - events[1][1] >= 0.010, events
    print("PASS Repeat waits between cycles and preserves step order")

    yeelume.save_config({"bulbs": [], "rooms": [], "scenes": [
        {"id": "empty", "name": "Empty", "mode": "timed", "steps": []},
    ]})
    statuses = []
    backend.statusMessage.connect(statuses.append)
    assert backend.applyScene("empty") is False
    for _ in range(5):
        drain()
    assert any("step" in status.lower() for status in statuses), statuses
    print("PASS empty Timed scenes are rejected with a step-specific message")
finally:
    backend._pool.shutdown(wait=True)
    tmp.cleanup()

print("ALL STEPS TESTS PASSED")
