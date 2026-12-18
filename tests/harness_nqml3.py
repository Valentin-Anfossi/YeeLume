import os
import sys, os, time, faulthandler, threading
faulthandler.enable()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mock_yeelight
mock_yeelight.serve_all()
time.sleep(0.3)
import yeelight
yeelight.CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "yl-mock-config.json")
from PySide6.QtCore import QCoreApplication, QTimer
import yeelight_qml as yq

app = QCoreApplication([])
t0 = time.time()
backend = yq.Backend()   # 3 lampes mock, AUCUN moteur QML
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
QTimer.singleShot(2500, lambda: (print(f"[{time.time()-t0:5.1f}s] setPower(0,True)", flush=True), backend.setPower(0, True)))
QTimer.singleShot(10000, app.quit)
app.exec()
print("FIN", flush=True)
