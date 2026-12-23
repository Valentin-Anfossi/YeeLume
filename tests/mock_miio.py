"""Mock miIO device (UDP 54321) for testing the provisioning flow without a real lamp.

Answers hello with a fake token in the checksum field, decrypts commands and
records them. Usage in a thread:
    srv = MockMiIO(); srv.start(); ... srv.received ... srv.stop()
"""
import hashlib
import json
import socket
import struct
import threading

from miio_aes import aes_cbc_encrypt, aes_cbc_decrypt

MIIO_PORT = 54321
FAKE_TOKEN = bytes(range(16))          # 000102...0f
FAKE_DEVICE_ID = 0x0ABCDEF0
DEV_TS = 1700000000                    # horloge interne du faux device


def _md5(b):
    return hashlib.md5(b).digest()


class MockMiIO:
    def __init__(self, host="127.0.0.1", port=MIIO_PORT):
        self.host, self.port = host, port
        self.received = []                 # list of (method, params)
        self.lan_ctrl = "0"
        self.wifi = None
        self._stop = threading.Event()
        self._th = None
        self._socket = None

    def start(self):
        # Bind synchronously so callers can connect as soon as start() returns.
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.host, self.port))
        sock.settimeout(0.3)
        self._socket = sock
        self._th = threading.Thread(target=self._serve, daemon=True)
        self._th.start()

    def stop(self):
        self._stop.set()
        if self._th:
            self._th.join(timeout=2)

    def _serve(self):
        s = self._socket
        while not self._stop.is_set():
            try:
                data, addr = s.recvfrom(4096)
            except socket.timeout:
                continue
            if len(data) == 32 and data[:2] == b"\x21\x31" and data[4:] == b"\xff" * 28:
                # hello → device_id + ts + token in checksum field
                resp = struct.pack(">HHIII", 0x2131, 32, 0, FAKE_DEVICE_ID, DEV_TS) + FAKE_TOKEN
                s.sendto(resp, addr)
                continue
            if len(data) < 32 or data[:2] != b"\x21\x31":
                continue
            # comme une vraie lampe : on ignore les paquets dont le ts ne colle pas à notre horloge
            pkt_ts = struct.unpack(">I", data[12:16])[0]
            if pkt_ts != (DEV_TS + 1) & 0xFFFFFFFF:
                continue
            enc = data[32:]
            key = _md5(FAKE_TOKEN)
            iv = _md5(key + FAKE_TOKEN)
            try:
                plain = aes_cbc_decrypt(key, iv, enc).rstrip(b"\x00")
                req = json.loads(plain.decode())
            except Exception:
                continue
            method, params = req.get("method"), req.get("params")
            self.received.append((method, params))
            if method == "miIO.info":
                result = {"model": "mock.color", "fw_ver": "1.0.0", "mac": "aa:bb:cc:dd:ee:ff"}
            elif method == "set_ps" and params and params[0] == "cfg_lan_ctrl":
                self.lan_ctrl = params[1]
                result = ["ok"]
            elif method == "miIO.config_router":
                self.wifi = params
                result = ["ok"]
            else:
                result = ["ok"]
            plain = json.dumps({"id": req.get("id"), "result": result}).encode() + b"\x00"
            enc = aes_cbc_encrypt(key, iv, plain)
            header16 = struct.pack(">HHIII", 0x2131, 32 + len(enc), 0, FAKE_DEVICE_ID, DEV_TS)
            s.sendto(header16 + _md5(header16 + FAKE_TOKEN + enc) + enc, addr)
        s.close()
