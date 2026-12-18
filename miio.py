"""Minimal miIO client (UDP 54321) — enough for Yeelight provisioning.

Used to:
  - handshake with a lamp in setup (softAP) mode and read its token
  - send miIO.config_router  (give the lamp your WiFi credentials)
  - send set_ps ["cfg_lan_ctrl","1"]  (switch LAN Control / developer mode on)

Packet format (see python-miio miio/protocol.py):
  header: magic 0x2131 | total_len u16 | unknown u32 | device_id u32 | ts u32 | checksum 16B
  checksum = md5(header[:16] + token + encrypted_payload)   (hello packet: 0xff * 28)
  payload  = AES-128-CBC(key=md5(token), iv=md5(key+token), PKCS7(json + b"\\x00"))
"""

import hashlib
import json
import socket
import struct
import time

from miio_aes import aes_cbc_encrypt, aes_cbc_decrypt

MIIO_PORT = 54321
LAN_PORT = 55443
HELLO = b"\x21\x31\x00\x20" + b"\xff" * 28


class MiIOError(Exception):
    pass


def _md5(b: bytes) -> bytes:
    return hashlib.md5(b).digest()


def handshake(ip: str, port: int = MIIO_PORT, timeout: float = 5.0):
    """Send miIO hello. Returns (device_id_int, token_bytes, device_ts).

    In setup mode the lamp reveals its token in the hello response's
    checksum field. If it answers 00..00 or ff..ff, the lamp is already
    provisioned (or its firmware hides the token) — reset it and retry.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.sendto(HELLO, (ip, port))
        data, _ = s.recvfrom(2048)
    if len(data) < 32 or data[:2] != b"\x21\x31":
        raise MiIOError(f"bad hello response from {ip} ({len(data)} bytes)")
    device_id = struct.unpack(">I", data[8:12])[0]
    device_ts = struct.unpack(">I", data[12:16])[0]
    token = data[16:32]
    if token in (b"\x00" * 16, b"\xff" * 16):
        raise MiIOError("lamp did not reveal its token — it is already set up "
                        "(or firmware hides it). Factory-reset the lamp and retry.")
    return device_id, token, device_ts


def _build_packet(token: bytes, device_id: int, payload: dict, msg_id: int,
                  ts: int) -> bytes:
    plain = json.dumps({"id": msg_id, **payload}).encode("utf-8") + b"\x00"
    key = _md5(token)
    iv = _md5(key + token)
    enc = aes_cbc_encrypt(key, iv, plain)
    header16 = struct.pack(">HHIII", 0x2131, 32 + len(enc), 0, device_id, ts)
    checksum = _md5(header16 + token + enc)
    return header16 + checksum + enc


def command(ip: str, token: bytes, method: str, params, port: int = MIIO_PORT,
            timeout: float = 5.0, retries: int = 2):
    """Send an encrypted miIO command, return the parsed 'result'.

    The header `ts` must be the device's own clock (from the hello response)
    + 1s — the lamp silently drops packets whose ts doesn't match its clock
    (this is what python-miio does: send_ts = device_ts + 1s).
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    device_id, device_ts = 0, 0
    try:
        try:
            s.sendto(HELLO, (ip, port))
            data, _ = s.recvfrom(2048)
            device_id = struct.unpack(">I", data[8:12])[0]
            device_ts = struct.unpack(">I", data[12:16])[0]
        except OSError:
            pass
        last_err = None
        for attempt in range(retries):
            try:
                pkt = _build_packet(token, device_id, {"method": method, "params": params},
                                    msg_id=int(time.time() * 1000) & 0x7FFFFFFF,
                                    ts=(device_ts + 1) & 0xFFFFFFFF)
                s.sendto(pkt, (ip, port))
                data, _ = s.recvfrom(4096)
                if len(data) < 32 or data[:2] != b"\x21\x31":
                    raise MiIOError("bad response")
                device_ts = struct.unpack(">I", data[12:16])[0]
                enc = data[32:]
                key = _md5(token)
                iv = _md5(key + token)
                plain = aes_cbc_decrypt(key, iv, enc).rstrip(b"\x00")
                resp = json.loads(plain.decode("utf-8"))
                if "error" in resp:
                    raise MiIOError(f"{method} -> {resp['error']}")
                return resp.get("result")
            except (OSError, ValueError, json.JSONDecodeError) as e:
                last_err = e
        raise MiIOError(f"{method} to {ip} failed: {last_err}")
    finally:
        s.close()


def device_info(ip: str, token: bytes):
    return command(ip, token, "miIO.info", [])


def configure_wifi(ip: str, token: bytes, ssid: str, passwd: str):
    """miIO.config_router — the lamp then leaves its AP and joins `ssid`."""
    return command(ip, token, "miIO.config_router",
                   {"ssid": ssid, "passwd": passwd, "uid": 0})


def set_lan_control(ip: str, token: bytes, on: bool):
    """Enable/disable LAN Control (developer mode, TCP 55443) — set_ps cfg_lan_ctrl."""
    return command(ip, token, "set_ps", ["cfg_lan_ctrl", "1" if on else "0"])


def port_open(ip: str, port: int = LAN_PORT, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def guess_setup_ip() -> str:
    """In setup mode the lamp is the gateway of its own AP: <our-subnet>.1."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("10.255.255.255", 1))  # no packet sent; just picks the route
        local = s.getsockname()[0]
    return local.rsplit(".", 1)[0] + ".1"
