"""Harnais de test : mock Yeelight local + app QML, actions utilisateur simulees, faulthandler actif."""
import os
import sys, os, time, faulthandler, threading
faulthandler.enable()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mock_yeelight
threading.Thread(target=mock_yeelight.serve, daemon=True).start()
time.sleep(0.3)

import yeelight
yeelight.CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "yl-mock-config.json")

from PySide6.QtGui import QGuiApplication
from PySide6.QtCore import QTimer, QUrl
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
import yeelight_qml as yq

QQuickStyle.setStyle("Fusion")
app = QGuiApplication([])
app.setPalette(yq.dark_palette())
t0 = time.time()
backend = yq.Backend()
engine = QQmlApplicationEngine()
engine.rootContext().setContextProperty("backend", backend)
engine.rootContext().setContextProperty("wheelImage", "file://" + yq.wheel_png_path())
engine.warnings.connect(lambda ws: [print("QML_WARN:", w.toString(), flush=True) for w in ws])
engine.load(QUrl.fromLocalFile(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qml", "main.qml")))
print(f"[{time.time()-t0:5.1f}s] roots={len(engine.rootObjects())}", flush=True)
backend.statusMessage.connect(lambda m: print(f"[{time.time()-t0:5.1f}s] STATUS: {m}", flush=True))

hb = QTimer(); hb.setInterval(1000)
last_beat = [time.time()]
def beat():
    last_beat[0] = time.time()
    print(f"[{time.time()-t0:5.1f}s] ALIVE rows={backend.model.rowCount()}", flush=True)
hb.timeout.connect(beat)
hb.start()

# watchdog : dump des stacks si le heartbeat bloque > 3s
state = {"stalled": False}
def watchdog():
    while True:
        time.sleep(0.5)
        if time.time() - last_beat[0] > 3 and not state["stalled"]:
            state["stalled"] = True
            print(f"\n===== STALL t={time.time()-t0:.1f}s — DUMP STACKS =====", flush=True)
            faulthandler.dump_traceback()
            print("===== FIN DUMP =====\n", flush=True)
            state["stalled"] = False
threading.Thread(target=watchdog, daemon=True).start()

QTimer.singleShot(800, backend.discover)
QTimer.singleShot(3000, lambda: (print(f"[{time.time()-t0:5.1f}s] USER setPower(0,True)", flush=True), backend.setPower(0, True)))
QTimer.singleShot(5000, lambda: (print(f"[{time.time()-t0:5.1f}s] USER setBrightness(0,70)", flush=True), backend.setBrightness(0, 70)))
QTimer.singleShot(7000, lambda: (print(f"[{time.time()-t0:5.1f}s] USER setColor(0,#3366FF)", flush=True), backend.setColor(0, "#3366FF")))
QTimer.singleShot(9000, lambda: (print(f"[{time.time()-t0:5.1f}s] USER setCt(0,2700)", flush=True), backend.setCt(0, 2700)))
QTimer.singleShot(11000, lambda: (print(f"[{time.time()-t0:5.1f}s] USER togglePower(0)", flush=True), backend.togglePower(0)))
QTimer.singleShot(20000, app.quit)
rc = app.exec()
print("FIN rc=", rc, flush=True)
