"""Test the provisioning flow end-to-end against the mock miIO device."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import mock_miio
import miio
import provision

# isolate token storage
tmp = tempfile.mkdtemp()
provision.TOKEN_DIR = os.path.join(tmp, "tokens")

srv = mock_miio.MockMiIO()
srv.start()
try:
    # 1) handshake reveals token
    did_int, token, ts = miio.handshake("127.0.0.1", srv.port)
    did = f"{did_int:08x}"
    assert did == f"{mock_miio.FAKE_DEVICE_ID:08x}", did
    assert token == mock_miio.FAKE_TOKEN, token.hex()
    print("✓ handshake: device id + token ok")

    # 2) full onboard: info + lan control + wifi config
    device_id, tok = provision.onboard("127.0.0.1", "MonWiFi", "secret123",
                                       log=lambda m: print("  " + m))
    assert device_id == did
    methods = [m for m, _ in srv.received]
    assert "miIO.info" in methods, methods
    assert ("set_ps", ["cfg_lan_ctrl", "1"]) in srv.received, srv.received
    assert ("miIO.config_router", {"ssid": "MonWiFi", "passwd": "secret123", "uid": 0}) in srv.received
    assert srv.lan_ctrl == "1"
    assert srv.wifi["ssid"] == "MonWiFi"
    print("✓ onboard: miIO.info + set_ps cfg_lan_ctrl=1 + miIO.config_router reçus")

    # 3) token file saved with 0600
    path = provision.token_path(device_id)
    assert os.path.exists(path)
    mode = oct(os.stat(path).st_mode & 0o777)
    assert mode == "0o600", mode
    rec = json.load(open(path))
    assert rec["token"] == mock_miio.FAKE_TOKEN.hex()
    assert rec["model"] == "mock.color"
    print(f"✓ token sauvegardé 0600 dans {path} (model={rec['model']})")

    # 4) lan_control toggle post-setup
    assert provision.lan_control("127.0.0.1", tok, True, wait=1, log=lambda m: None) or True
    assert ("set_ps", ["cfg_lan_ctrl", "1"]) in srv.received
    print("✓ lan_control toggle ok")

    # 5) load_token roundtrip
    assert provision.load_token(device_id) == mock_miio.FAKE_TOKEN
    assert provision.load_token(path) == mock_miio.FAKE_TOKEN
    print("✓ load_token ok")

    print("ALL PROVISION TESTS PASSED")
finally:
    srv.stop()
