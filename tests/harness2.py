"""Bissection du stall : switches via env.
NO_QML=1   -> pas de moteur QML (QCoreApplication seul)
NO_PROPS=1 -> _on_props neutralisé (pas de dataChanged depuis les notifications)
"""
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

NO_QML = os.environ.get("NO_QML") == "1"
NO_PROPS = os.environ.get("NO_PROPS") == "1"
NO_EMIT = os.environ.get("NO_EMIT") == "1"

from PySide6.QtCore import QCoreApplication, QTimer, QUrl
from PySide6.QtGui import QGuiApplication
import yeelight_qml as yq

app = QGuiApplication([]) if not NO_QML else QCoreApplication([])
if not NO_QML:
    app.setPalette(yq.dark_palette())
t0 = time.time()
backend = yq.Backend()
if NO_PROPS:
    backend._on_props = lambda host, params: None
if NO_EMIT:
    backend.model.row_changed = lambda row: None   # dataChanged jamais émis

if not NO_QML:
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    QQuickStyle.setStyle("Fusion")
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("wheelImage", "file://" + yq.wheel_png_path())
    engine.load(QUrl.fromLocalFile(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qml", "main.qml")))
    print(f"[{time.time()-t0:5.1f}s] roots={len(engine.rootObjects())}", flush=True)

backend.statusMessage.connect(lambda m: print(f"[{time.time()-t0:5.1f}s] STATUS: {m}", flush=True))
last_beat = [time.time()]
hb = QTimer(); hb.setInterval(1000)
def beat():
    last_beat[0] = time.time()
    print(f"[{time.time()-t0:5.1f}s] ALIVE", flush=True)
hb.timeout.connect(beat); hb.start()

def watchdog():
    while True:
        time.sleep(0.5)
        if time.time() - last_beat[0] > 3:
            print(f"[{time.time()-t0:5.1f}s] *** STALL *** — inspection des threads:", flush=True)
            import glob
            for p in sorted(glob.glob("/proc/self/task/*")):
                try:
                    tid = p.rsplit("/", 1)[1]
                    comm = open(p + "/comm").read().strip()
                    state = open(p + "/stat").read().split(")")[-1].split()[0]
                    wchan = open(p + "/wchan").read().strip()
                    print(f"    tid={tid} comm={comm} state={state} wchan={wchan}", flush=True)
                except OSError:
                    pass
            faulthandler.dump_traceback()
            return
threading.Thread(target=watchdog, daemon=True).start()

QTimer.singleShot(2500, lambda: (print(f"[{time.time()-t0:5.1f}s] USER setPower(0,True)", flush=True), backend.setPower(0, True)))
QTimer.singleShot(12000, app.quit)
app.exec()
print("FIN", flush=True)
