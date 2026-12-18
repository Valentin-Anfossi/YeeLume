"""E2E du wizard de provisioning via le backend GUI (mock miIO, nmcli simulé).
Chemin succès + chemin échec (reconnexion auto + re-scan dans les deux cas)."""
import os, sys, time, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, HERE)
import yeelight
yeelight.CONFIG_PATH = os.path.join(HERE, "yl-mock-config.json")
import provision, mock_miio, miio
provision.TOKEN_DIR = os.path.join(tempfile.mkdtemp(), "tokens")
calls = []
provision.current_connection = lambda: "HomeWifi"
provision.join_ap = lambda ssid: calls.append(("join", ssid))
provision.reconnect = lambda name: calls.append(("reconnect", name))
miio.guess_setup_ip = lambda: "127.0.0.1"

from PySide6.QtWidgets import QApplication
app = QApplication([])
import yeelight_qml
b = yeelight_qml.Backend()
discovered = []
b.discover = lambda: discovered.append(1)
ev = {"join_done": [], "ap_joined": [], "done": [], "log": []}
b.provJoinDone.connect(lambda ok, msg: ev["join_done"].append((ok, msg)))
b.provApJoined.connect(lambda ip: ev["ap_joined"].append(ip))
b.provDone.connect(lambda ok, msg: ev["done"].append((ok, msg)))
b.provLog.connect(lambda s: ev["log"].append(s))

def pump(sec):
    t0 = time.time()
    while time.time() - t0 < sec:
        app.processEvents(); time.sleep(0.05)

srv = mock_miio.MockMiIO(); srv.start(); time.sleep(0.3)

# étape 0→1 : join AP
b.joinAp("yeelink-light-mock"); pump(3)
print("join_done:", ev["join_done"], "| ap_joined:", ev["ap_joined"])
assert ev["join_done"] and ev["join_done"][0][0] is True and ev["ap_joined"] == ["127.0.0.1"]

# étape 1→2 : pair (succès)
ev["done"].clear()
b.runOnboard("MonWiFi", "secret123"); pump(8)
print("done:", ev["done"], "| calls:", calls, "| discovered:", len(discovered))
assert ev["done"] and ev["done"][0][0] is True
assert ("reconnect", "HomeWifi") in calls and len(discovered) == 1
assert ("set_ps", ["cfg_lan_ctrl", "1"]) in srv.received
print("SUCCESS PATH OK")

# chemin échec : le mock est mort → handshake/commandes time out
srv.stop(); time.sleep(0.3)
ev["done"].clear(); calls.clear(); discovered.clear()
b.runOnboard("MonWiFi", "x"); pump(15)
print("fail done:", ev["done"], "| reconnect:", ("reconnect", "HomeWifi") in calls, "| discovered:", len(discovered))
assert ev["done"] and ev["done"][0][0] is False
assert ("reconnect", "HomeWifi") in calls and len(discovered) == 1
print("FAIL PATH OK (reconnect + rescan quand même)")
print("WIZARD HARNESS: ALL PASSED")
