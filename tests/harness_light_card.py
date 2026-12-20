"""Test QML réel de la light card, avec backend et lampe mockés."""
import os
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
tmp = tempfile.TemporaryDirectory(prefix="yl-light-card-")
os.environ["HOME"] = tmp.name
os.environ["YEELUME_CONFIG_DIR"] = os.path.join(tmp.name, "config")
os.environ["YEELUME_COMMAND_INTERVAL_SECONDS"] = "0"

import yeelume
from PySide6.QtCore import QMetaObject, Q_ARG, QObject, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtTest import QTest
import yeelume_qml as yq


class FakeBulb:
    host = "fake-light-card"
    is_connected = True

    def __init__(self):
        self.props = {"power": "on", "bright": "45", "color_mode": "1",
                      "rgb": "16711680", "ct": "4000", "model": "color",
                      "flowing": "0", "delayoff": "0"}
        self.calls = []
        self.lock = threading.Lock()

    def record(self, name, *args):
        with self.lock:
            self.calls.append((name, args))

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


app = QGuiApplication([])
yeelume.CONFIG_DIR = os.path.join(tmp.name, "config")
yeelume.CONFIG_PATH = os.path.join(yeelume.CONFIG_DIR, "config.json")
yeelume.save_config({"bulbs": [], "rooms": [], "scenes": [],
                     "effect": "smooth", "duration": 400, "language": "en"})
backend = yq.Backend()
backend._ui_timer.stop()
backend._notify_timer.stop()
fake = FakeBulb()
backend.model.set_rows([{"host": fake.host, "id": "local-card",
                         "yeelight_id": "0x1", "name": "Card fake",
                         "bulb": fake, "snap": None}])
engine = None


def drain():
    app.processEvents()
    backend._drain_notify_q()


def wait_for(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        drain()
        if predicate():
            return True
        time.sleep(0.005)
    return False


def invoke(root, name, *args):
    qargs = [Q_ARG("QVariant", arg) for arg in args]
    ok = QMetaObject.invokeMethod(root, name, Qt.DirectConnection, *qargs)
    drain()
    assert ok, "QML invoke failed: " + name


def items(root):
    result = []
    def walk(item):
        if item is None:
            return
        result.append(item)
        for child in item.childItems():
            walk(child)
    walk(root.contentItem())
    return result


def by_name(root, name):
    return next(item for item in items(root) if item.objectName() == name)


try:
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
    drain()
    invoke(root, "recountOnline")
    assert root.property("lightMode") == "ct", root.property("lightMode")
    assert by_name(root, "lightCtControls").isVisible()
    assert not by_name(root, "lightColorWheel").isVisible()
    print("PASS light card defaults to CT and hides the RGB wheel")

    invoke(root, "sendLightState")
    assert wait_for(lambda: len(fake.calls) >= 1), fake.calls
    assert fake.calls[0][0] == "scene_flow", fake.calls
    assert fake.calls[0][1][0] == "400, 2, 4000, 45", fake.calls
    print("PASS QML CT command includes power, brightness and temperature")

    invoke(root, "setLightMode", "rgb")
    assert wait_for(lambda: len(fake.calls) >= 2), fake.calls
    assert root.property("lightMode") == "rgb"
    assert by_name(root, "lightColorWheel").isVisible()
    assert not by_name(root, "lightCtControls").isVisible()
    assert fake.calls[1][1][0] == "400, 1, 16711680, 45", fake.calls
    print("PASS QML RGB toggle preserves raw RGB and switches visible controls")

    slider = by_name(root, "lightBrightnessSlider")
    slider.setProperty("value", 67)
    invoke(root, "sendLightState")
    assert wait_for(lambda: len(fake.calls) >= 3), fake.calls
    assert fake.calls[2][1][0] == "400, 1, 16711680, 67", fake.calls
    invoke(root, "setLightMode", "ct")
    assert wait_for(lambda: len(fake.calls) >= 4), fake.calls
    ct_slider = by_name(root, "lightCtSlider")
    ct_slider.setProperty("value", 3000)
    invoke(root, "sendLightState")
    assert wait_for(lambda: len(fake.calls) >= 5), fake.calls
    assert fake.calls[4][1][0] == "400, 2, 3000, 67", fake.calls
    print("PASS QML sliders always resend the complete current UI state")

    invoke(root, "sendLightStateWithPower", True)
    assert wait_for(lambda: len(fake.calls) >= 6), fake.calls
    assert fake.calls[5][1][0] == "400, 2, 3000, 67", fake.calls
    print("PASS QML power variant invokes the six-argument full-state slot")
    assert not warnings, warnings
finally:
    if engine is not None:
        engine.deleteLater()
    backend._pool.shutdown(wait=True)
    tmp.cleanup()

print("ALL LIGHT CARD TESTS PASSED")
