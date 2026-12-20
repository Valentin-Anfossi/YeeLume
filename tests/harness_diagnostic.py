"""Tests du panneau Diagnostic et du trace JSON-RPC, sans lampe réelle."""
import os
import sys
import tempfile
import threading
import time
import socket

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

tmp = tempfile.TemporaryDirectory(prefix="yl-diagnostic-")
os.environ["HOME"] = tmp.name
os.environ["YEELUME_CONFIG_DIR"] = os.path.join(tmp.name, "config")
os.environ["YEELUME_COMMAND_INTERVAL_SECONDS"] = "0"

import yeelume
import mock_yeelume
from PySide6.QtCore import QMetaObject, Q_ARG, QObject, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
import yeelume_qml as yq


def test_send_lock_rechecks_cancellation():
    """Le guard est revérifié sous le send_lock, sans écrire de trame stale."""
    sock = socket.socket()
    sock.bind(("127.0.0.2", 0))
    port = sock.getsockname()[1]
    sock.close()
    threading.Thread(target=mock_yeelume.serve,
                     args=("127.0.0.2", port, "color"), daemon=True).start()
    time.sleep(0.1)
    bulb = yeelume.Bulb("127.0.0.2", port=port, timeout=1,
                        rate_limiter=yeelume.CommandRateLimiter(0))

    class BlockingLock:
        def __init__(self):
            self.entered = threading.Event()
            self.release = threading.Event()

        def __enter__(self):
            self.entered.set()
            assert self.release.wait(2), "send lock release timed out"
            return self

        def __exit__(self, *args):
            return False

    lock = BlockingLock()
    state = {"current": True}
    errors = []

    def work():
        try:
            with yeelume.call_cancellation(lambda: state["current"], lock):
                bulb.call("set_power", ["on", "sudden", 0])
        except Exception as e:
            errors.append(e)

    thread = threading.Thread(target=work, daemon=True)
    try:
        thread.start()
        assert lock.entered.wait(2), "call did not reach the send lock"
        state["current"] = False       # annulation pendant l'attente du verrou
        lock.release.set()
        thread.join(2)
        assert not thread.is_alive(), "call stayed blocked after lock release"
        assert len(errors) == 1 and isinstance(errors[0], yeelume.CommandSuperseded), errors
        assert mock_yeelume.servers["127.0.0.2"]["power"] == "off"
    finally:
        lock.release.set()
        thread.join(2)
        bulb.close()
    print("PASS send-lock cancellation is rechecked before any TCP write")


def test_raw_tcp_trace():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    threading.Thread(target=mock_yeelume.serve,
                     args=("127.0.0.1", port, "color"), daemon=True).start()
    time.sleep(0.2)
    bulb = yeelume.Bulb("127.0.0.1", port=port, timeout=1,
                        rate_limiter=yeelume.CommandRateLimiter(0))
    events = []
    try:
        result = bulb.call("set_scene", ["color", 123, 80], trace=events.append)
        assert result == ["ok"], result
    finally:
        bulb.close()
    assert [event["direction"] for event in events] == ["out", "in"], events
    assert events[0]["payload"]["method"] == "set_scene"
    assert events[0]["payload"]["params"] == ["color", 123, 80]
    assert events[1]["payload"]["result"] == ["ok"]
    print("PASS raw TCP out/in JSON-RPC trace")


class FakeDiagnosticBulb:
    host = "fake-diagnostic"
    is_connected = True

    def __init__(self):
        self.props = {"power": "off", "bright": "100", "color_mode": "2",
                      "rgb": "16711680", "ct": "4000", "model": "color",
                      "fw_ver": "42"}
        self.ssdp = {"support": "get_prop set_power set_bright set_scene start_cf stop_cf"}
        self.calls = []
        self.error = None
        self.gate = False
        self.call_started = threading.Event()
        self.release_call = threading.Event()
        self.release_call.set()

    def call(self, method, params=None, timeout=None, trace=None):
        params = list(params or [])
        self.calls.append((method, params))
        self.call_started.set()
        if self.gate:
            assert self.release_call.wait(3), "diagnostic gate timed out"
        if trace is not None:
            trace({"direction": "out", "host": self.host, "method": method,
                   "id": 1, "payload": {"id": 1, "method": method, "params": params}})
        if self.error is not None:
            if trace is not None:
                trace({"direction": "error", "host": self.host, "method": method,
                       "id": 1, "error": str(self.error)})
            raise self.error
        response = {"id": 1, "result": ["ok"]}
        if trace is not None:
            trace({"direction": "in", "host": self.host, "method": method,
                   "id": 1, "payload": response})
        return response["result"]

    def flow_stop(self):
        return ["ok"]


app = QGuiApplication([])
QQuickStyle.setStyle("Fusion")
yeelume.CONFIG_DIR = os.environ["YEELUME_CONFIG_DIR"]
yeelume.CONFIG_PATH = os.path.join(yeelume.CONFIG_DIR, "config.json")
yeelume.save_config({"bulbs": [], "rooms": [], "scenes": []})
backend = yq.Backend()
backend._ui_timer.stop()
backend._notify_timer.stop()
fake = FakeDiagnosticBulb()
backend.model.set_rows([{"host": fake.host, "id": "local-diagnostic",
                         "yeelight_id": "0x1", "name": "Fake diagnostic",
                         "bulb": fake, "snap": None}])
logs = []
busy_events = []
backend.diagnosticLog.connect(logs.append)
backend.diagnosticBusyChanged.connect(busy_events.append)


def drain():
    app.processEvents()
    backend._drain_notify_q()


def wait_for(predicate, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        drain()
        if predicate():
            return True
        time.sleep(0.002)
    return False


def reset_fake():
    fake.calls.clear()
    fake.error = None
    fake.gate = False
    fake.call_started.clear()
    fake.release_call.set()
    logs.clear()
    busy_events.clear()
    with backend._scene_lock:
        backend._scene_owners.clear()
        backend._scene_tokens.clear()
        backend._manual_tokens.clear()
        backend._pending_commands.clear()
        backend._scene_flow_active.clear()


def wait_done():
    assert wait_for(lambda: any(event.get("direction") == "done" for event in logs)), logs
    return next(event for event in reversed(logs) if event.get("direction") == "done")


def visual_items(root):
    items = []
    def walk(item):
        if item is None:
            return
        items.append(item)
        for child in item.childItems():
            walk(child)
    walk(root.contentItem())
    return items


def variant(value):
    return value.toVariant() if hasattr(value, "toVariant") else value


def invoke(root, name, *args):
    qargs = [Q_ARG("QVariant", arg) for arg in args]
    ok = QMetaObject.invokeMethod(root, name, Qt.DirectConnection, *qargs)
    app.processEvents()
    time.sleep(0.04)
    app.processEvents()
    assert ok, "QML invoke failed: " + name


engine = None
try:
    test_send_lock_rechecks_cancellation()
    test_raw_tcp_trace()

    reset_fake()
    assert backend.runDiagnostic(0, "set_scene", ["color", 123, 80]) is True
    done = wait_done()
    assert done["ok"] is True, done
    assert fake.calls == [("set_scene", ["color", 123, 80])], fake.calls
    directions = [event.get("direction") for event in logs]
    assert directions == ["local", "out", "in", "done"], directions
    assert logs[0]["capabilities"]["support"].startswith("get_prop")
    assert busy_events == [True, False], busy_events
    print("PASS backend diagnostic capabilities, out/in/done and busy")

    reset_fake()
    fake.error = yeelume.BulbError("client quota exceeded")
    assert backend.runDiagnostic(0, "set_scene", ["cf", 1, 1, "400, 1, 255, 80"]) is True
    done = wait_done()
    assert done["ok"] is False
    assert any("quota" in str(event.get("error", "")).lower() for event in logs), logs
    assert sum(event.get("direction") == "error" for event in logs) == 1, logs
    assert len(fake.calls) == 1, fake.calls
    print("PASS quota error is visible once without a command burst")

    reset_fake()
    fake.gate = True
    fake.release_call.clear()
    assert backend.runDiagnostic(0, "get_prop", ["power"]) is True
    assert wait_for(fake.call_started.is_set), "first diagnostic did not start"
    assert backend.runDiagnostic(0, "get_prop", ["bright"]) is False
    fake.release_call.set()
    wait_done()
    assert len(fake.calls) == 1, fake.calls
    print("PASS concurrent diagnostic is rejected while busy")

    reset_fake()
    assert backend.runDiagnostic(0, "bad\nmethod", []) is False
    drain()
    assert logs[-1]["direction"] == "error"
    backend.model.row(0)["bulb"] = None
    assert backend.runDiagnostic(0, "get_prop", ["power"]) is False
    drain()
    assert "hors ligne" in logs[-1]["error"]
    backend.model.row(0)["bulb"] = fake
    print("PASS invalid method and offline lamp are rejected")

    # Panneau QML réel avec la même fausse lampe.
    reset_fake()
    engine = QQmlApplicationEngine()
    warnings = []
    engine.warnings.connect(lambda ws: [warnings.append(w.toString()) for w in ws])
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("wheelImage", "file://" + yq.wheel_png_path())
    engine.rootContext().setContextProperty("appIcon", "file://" + os.path.join(ROOT, "assets", "icon.png"))
    engine.load(QUrl.fromLocalFile(os.path.join(ROOT, "qml", "main.qml")))
    assert engine.rootObjects(), "no QML root"
    root = engine.rootObjects()[0]
    QTest.qWaitForWindowExposed(root)
    root.setProperty("settingsMode", True)
    root.setProperty("settingsCatIndex", 2)
    invoke(root, "recountOnline")
    assert root.property("diagnosticRow") == 0
    assert len(variant(root.property("diagnosticPresets"))) >= 14
    invoke(root, "applyDiagnosticPreset", 7)
    assert variant(root.property("diagnosticMethod")) == "set_scene"
    assert "color" in variant(root.property("diagnosticParamsText"))

    root.setProperty("diagnosticParamsText", "not json")
    invoke(root, "runDiagnostic")
    qml_logs = variant(root.property("diagnosticLogs"))
    assert qml_logs[-1]["direction"] == "error", qml_logs
    invoke(root, "applyDiagnosticPreset", 7)
    invoke(root, "runDiagnostic")
    assert wait_for(lambda: any(event.get("direction") == "done"
                                for event in variant(root.property("diagnosticLogs")))), logs
    qml_logs = variant(root.property("diagnosticLogs"))
    assert any(event.get("direction") == "out" for event in qml_logs), qml_logs
    assert any(event.get("direction") == "in" for event in qml_logs), qml_logs
    assert root.property("diagnosticBusy") is False

    items = visual_items(root)
    panel = next(item for item in items if item.objectName() == "diagnosticPanel")
    log_list = next(item for item in items if item.objectName() == "diagnosticLogList")
    assert panel.isVisible() and log_list.isVisible()
    assert log_list.height() >= 50, log_list.height()
    assert log_list.property("count") >= 3, log_list.property("count")
    root.setWidth(720)
    root.setHeight(470)
    time.sleep(0.15)
    app.processEvents()
    assert log_list.height() >= 40, log_list.height()
    print("PASS QML presets, editable JSON, logs and minimum-size layout")
    assert not warnings, warnings
finally:
    fake.release_call.set()
    if engine is not None:
        engine.deleteLater()
    backend._ui_timer.stop()
    backend._notify_timer.stop()
    backend._pool.shutdown(wait=True)
    tmp.cleanup()

print("ALL DIAGNOSTIC TESTS PASSED")
