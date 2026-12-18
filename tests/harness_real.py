import os
import sys, os, time, faulthandler, threading
faulthandler.enable()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtGui import QGuiApplication
from PySide6.QtCore import QTimer, QUrl
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
import yeelight_qml as yq

app = QGuiApplication([]); app.setPalette(yq.dark_palette())
t0 = time.time()
backend = yq.Backend()   # vraie config (~/.config/yeelight-kde/config.json)
QQuickStyle.setStyle("Fusion")
engine = QQmlApplicationEngine()
engine.rootContext().setContextProperty("backend", backend)
engine.rootContext().setContextProperty("wheelImage", "file://" + yq.wheel_png_path())
engine.warnings.connect(lambda ws: [print("QML_WARN:", w.toString(), flush=True) for w in ws])
engine.load(QUrl.fromLocalFile(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qml", "main.qml")))
print(f"[{time.time()-t0:5.1f}s] roots={len(engine.rootObjects())}", flush=True)
backend.statusMessage.connect(lambda m: print(f"[{time.time()-t0:5.1f}s] STATUS: {m}", flush=True))
last = [time.time()]
hb = QTimer(); hb.setInterval(1000)
hb.timeout.connect(lambda: (last.__setitem__(0, time.time()), print(f"[{time.time()-t0:5.1f}s] ALIVE rows={backend.model.rowCount()}", flush=True)))
hb.start()
def wd():
    while True:
        time.sleep(0.5)
        if time.time() - last[0] > 3:
            print(f"[{time.time()-t0:5.1f}s] *** STALL ***", flush=True); return
threading.Thread(target=wd, daemon=True).start()

QTimer.singleShot(2500, lambda: (print(f"[{time.time()-t0:5.1f}s] USER setPower(0,False)", flush=True), backend.setPower(0, False)))
QTimer.singleShot(5000, lambda: (print(f"[{time.time()-t0:5.1f}s] USER setPower(0,True) [restore]", flush=True), backend.setPower(0, True)))
QTimer.singleShot(6000, lambda: print(f"[{time.time()-t0:5.1f}s] état final row0: {backend.bulbInfo(0)}", flush=True))
QTimer.singleShot(10000, app.quit)
app.exec()
print("FIN", flush=True)
