import os
import sys, os, time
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
backend = yq.Backend()   # .1=color .2=colora .3=strip6
backend.statusMessage.connect(lambda m: print(f"[{time.time()-t0:5.1f}s] STATUS: {m}", flush=True))
HEX_ROLE = [k for k, v in yq.ROLE_KEYS.items() if v == b"hex"][0]

def dump():
    s1 = mock_yeelight.servers["127.0.0.1"]
    s3 = mock_yeelight.servers["127.0.0.3"]
    info0 = backend.bulbInfo(0)
    info2 = backend.bulbInfo(2)
    idx0 = backend.model.index(0, 0)
    idx2 = backend.model.index(2, 0)
    print(f"[{time.time()-t0:5.1f}s] color .1: ct={s1['ct']} | info ct={info0['ct']} hex={info0['hex']} (attendu ct=2700 hex=#FFA757) | model hex={backend.model.data(idx0, HEX_ROLE)}", flush=True)
    print(f"[{time.time()-t0:5.1f}s] strip .3: ct={s3['ct']} rgb={s3['rgb']} | info ct={info2['ct']} hex={info2['hex']} (émulation strip: rgb de ct+1000K attendu) | model hex={backend.model.data(idx2, HEX_ROLE)}", flush=True)
    app.quit()

def check():
    backend.setCt(2, 2700)   # strip6 → émulation RGB + ct local
    backend.setCt(0, 2700)   # color → vrai CT + ct local
    QTimer.singleShot(1200, dump)

QTimer.singleShot(2500, check)
app.exec()
