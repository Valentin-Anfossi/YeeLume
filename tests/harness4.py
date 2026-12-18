import os
import sys, os, time, faulthandler, threading
faulthandler.enable()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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

app = QGuiApplication([]); app.setPalette(yq.dark_palette())
t0 = time.time()
backend = yq.Backend()
QQuickStyle.setStyle("Fusion")
engine = QQmlApplicationEngine()
engine.rootContext().setContextProperty("backend", backend)
engine.rootContext().setContextProperty("wheelImage", "file://" + yq.wheel_png_path())
engine.load(QUrl.fromLocalFile(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qml", "main.qml")))
backend.statusMessage.connect(lambda m: print(f"[{time.time()-t0:5.1f}s] STATUS: {m}", flush=True))
last = [time.time()]
hb = QTimer(); hb.setInterval(1000)
hb.timeout.connect(lambda: (last.__setitem__(0, time.time()), print(f"[{time.time()-t0:5.1f}s] ALIVE", flush=True)))
hb.start()
def wd():
    while True:
        time.sleep(0.5)
        if time.time() - last[0] > 3:
            print(f"[{time.time()-t0:5.1f}s] *** STALL ***", flush=True); return
threading.Thread(target=wd, daemon=True).start()

# PAS de commande lampe : on émet dataChanged directement depuis le thread principal
QTimer.singleShot(2500, lambda: (print(f"[{time.time()-t0:5.1f}s] MAIN thread: row_changed(0) direct", flush=True), backend.model.row_changed(0)))
QTimer.singleShot(10000, app.quit)
app.exec()
print("FIN", flush=True)
