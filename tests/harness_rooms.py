"""Test rooms + rename contre le mock multi-lampes, avec heartbeat anti-stall."""
import os
import sys, os, time, faulthandler, threading, json
faulthandler.enable()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mock_yeelight
mock_yeelight.serve_all()
time.sleep(0.3)

import yeelight
HERE = os.path.dirname(os.path.abspath(__file__))
yeelight.CONFIG_PATH = os.path.join(HERE, "yl-mock-config.json")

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
engine.warnings.connect(lambda ws: [print("QML_WARN:", w.toString(), flush=True) for w in ws])
engine.load(QUrl.fromLocalFile(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qml", "main.qml")))
print(f"[{time.time()-t0:5.1f}s] roots={len(engine.rootObjects())}", flush=True)
backend.statusMessage.connect(lambda m: print(f"[{time.time()-t0:5.1f}s] STATUS: {m}", flush=True))

last = [time.time()]
hb = QTimer(); hb.setInterval(1000)
hb.timeout.connect(lambda: (last.__setitem__(0, time.time()), print(f"[{time.time()-t0:5.1f}s] ALIVE rows={backend.model.rowCount()} rooms={len(backend.rooms())}", flush=True)))
hb.start()
def wd():
    while True:
        time.sleep(0.5)
        if time.time() - last[0] > 3:
            print(f"[{time.time()-t0:5.1f}s] *** STALL ***", flush=True)
            faulthandler.dump_traceback()
            return
threading.Thread(target=wd, daemon=True).start()

def dump():
    print(f"[{time.time()-t0:5.1f}s] bulbs:", [backend.bulbInfo(i) for i in range(backend.model.rowCount())], flush=True)
    print(f"[{time.time()-t0:5.1f}s] rooms:", backend.rooms(), flush=True)
    print(f"[{time.time()-t0:5.1f}s] config:", json.load(open(yeelight.CONFIG_PATH)), flush=True)

# scénario : rename, create room, actions room, edit room, delete room
QTimer.singleShot(2000, lambda: (print(f"[{time.time()-t0:5.1f}s] renameBulb(0,'Bureau')", flush=True), backend.renameBulb(0, "Bureau")))
QTimer.singleShot(3000, lambda: (print(f"[{time.time()-t0:5.1f}s] createRoom('Salon',[.1,.2])", flush=True), backend.createRoom("Salon", "🛋️", ["127.0.0.1", "127.0.0.2"])))
QTimer.singleShot(4000, lambda: (print(f"[{time.time()-t0:5.1f}s] roomSetPower('Salon',True)", flush=True), backend.roomSetPower("Salon", True)))
QTimer.singleShot(5000, lambda: (print(f"[{time.time()-t0:5.1f}s] roomSetColor('Salon','#00FF00')", flush=True), backend.roomSetColor("Salon", "#00FF00")))
QTimer.singleShot(6000, lambda: (print(f"[{time.time()-t0:5.1f}s] roomSetBrightness('Salon',33)", flush=True), backend.roomSetBrightness("Salon", 33)))
QTimer.singleShot(7000, lambda: (print(f"[{time.time()-t0:5.1f}s] updateRoom('Salon','Maison',[.1,.3])", flush=True), backend.updateRoom("Salon", "Maison", "🌙", ["127.0.0.1", "127.0.0.3"])))
QTimer.singleShot(8000, lambda: (print(f"[{time.time()-t0:5.1f}s] roomSetFlow('Maison',True)", flush=True), backend.roomSetFlow("Maison", True)))
QTimer.singleShot(9000, lambda: (print(f"[{time.time()-t0:5.1f}s] roomSetFlow('Maison',False)", flush=True), backend.roomSetFlow("Maison", False)))
QTimer.singleShot(10000, lambda: (print(f"[{time.time()-t0:5.1f}s] deleteRoom('Maison')", flush=True), backend.deleteRoom("Maison")))
QTimer.singleShot(10500, lambda: (print(f"[{time.time()-t0:5.1f}s] createRoom('Test',[.1,.2,.3])", flush=True), backend.createRoom("Test", "⭐", ["127.0.0.1", "127.0.0.2", "127.0.0.3"])))
QTimer.singleShot(11000, lambda: (print(f"[{time.time()-t0:5.1f}s] roomSetCt('Test',2700)", flush=True), backend.roomSetCt("Test", 2700)))
QTimer.singleShot(11500, lambda: (print(f"[{time.time()-t0:5.1f}s] setMaxBright(0,50) + setBrightness(0,100) → device doit recevoir 50", flush=True), backend.setMaxBright(0, 50), backend.setBrightness(0, 100)))
QTimer.singleShot(12500, lambda: print(f"[{time.time()-t0:5.1f}s] état mock .1: bright={mock_yeelight.servers['127.0.0.1']['bright']} ct={mock_yeelight.servers['127.0.0.1']['ct']} (attendu bright=50, ct=2700 via room)", flush=True))
QTimer.singleShot(13000, dump)
QTimer.singleShot(14000, app.quit)
app.exec()
print("FIN", flush=True)
