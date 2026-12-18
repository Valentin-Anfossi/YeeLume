"""WiFi provisioning (softAP) + LAN-control toggle for Yeelight lamps — fully local.

Flow for a factory-reset lamp (it broadcasts an open AP "yeelink-light-*"):
  1. connect this computer to that AP (see scan_aps()/join_ap() helpers, nmcli)
  2. onboard(): miIO handshake → token → save token (0600) → miIO.info →
     set_ps cfg_lan_ctrl=1 (LAN Control ON) → miIO.config_router (home WiFi)
  3. reconnect to your own WiFi; the lamp gets a DHCP lease and port 55443 opens

Post-setup LAN-control toggle: lan_control(ip, token, on) + wait for port 55443.
"""

import json
import os
import subprocess
import time

import miio

CONFIG_DIR = os.path.expanduser("~/.config/yeelight-kde")
TOKEN_DIR = os.path.join(CONFIG_DIR, "tokens")


def _save_private(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
    os.chmod(path, 0o600)


def token_path(device_id: str) -> str:
    return os.path.join(TOKEN_DIR, f"yeelight-{device_id}.json")


def save_token(device_id, token: bytes, extra: dict | None = None):
    rec = {"device_id": device_id, "token": token.hex()}
    if extra:
        rec.update(extra)
    path = token_path(device_id)
    _save_private(path, rec)
    return path


def load_token(device_id_or_path: str) -> bytes:
    path = device_id_or_path
    if not path.endswith(".json"):
        path = token_path(device_id_or_path)
    with open(os.path.expanduser(path)) as f:
        return bytes.fromhex(json.load(f)["token"])


def onboard(ip: str, ssid: str, passwd: str, lan_control: bool = True, log=print):
    """Full setup-mode provisioning of a reset lamp at `ip` (its AP gateway)."""
    device_id_int, token, _ts = miio.handshake(ip)
    device_id = f"{device_id_int:08x}"
    log(f"✓ handshake ok — device id {device_id}, token récupéré")
    path = save_token(device_id, token)
    log(f"✓ token sauvegardé (0600) dans {path}")
    try:
        info = miio.device_info(ip, token) or {}
        save_token(device_id, token, extra={
            "model": info.get("model"), "fw": info.get("fw_ver"), "mac": info.get("mac")})
        log(f"✓ lampe: {info.get('model')} fw {info.get('fw_ver')} mac {info.get('mac')}")
    except miio.MiIOError as e:
        log(f"! miIO.info a échoué (pas grave): {e}")
    if lan_control:
        miio.set_lan_control(ip, token, True)
        log("✓ LAN Control activé (set_ps cfg_lan_ctrl=1) — port 55443 ouvert")
    miio.configure_wifi(ip, token, ssid, passwd)
    log(f"✓ identifiants WiFi envoyés (miIO.config_router) — la lampe rejoint « {ssid} »")
    return device_id, token


def lan_control(ip: str, token: bytes, on: bool, wait: int = 10, log=print) -> bool:
    """Toggle LAN control on an already-provisioned lamp; wait for port 55443."""
    miio.set_lan_control(ip, token, on)
    log(f"✓ set_ps cfg_lan_ctrl={'1' if on else '0'} envoyé à {ip}")
    for i in range(wait):
        if miio.port_open(ip) == on:
            log(f"✓ port 55443 {'ouvert' if on else 'fermé'} — confirmé")
            return True
        time.sleep(1)
    log(f"! port 55443 encore {'fermé' if on else 'ouvert'} après {wait}s")
    return False


# ---- WiFi helpers (NetworkManager) ----

def scan_aps(log=print):
    """List open 'yeelink-*' APs broadcast by lamps in setup mode."""
    try:
        out = subprocess.run(
            ["nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list"],
            capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(f"nmcli indisponible: {e}")
    aps = [l.split(":")[0] for l in out.splitlines()
           if l.lower().startswith("yeelink") or "yeelight" in l.lower()]
    log("AP lampes détectés: " + (", ".join(aps) if aps else "aucun — reset la lampe (5× on/off)"))
    return aps


def join_ap(ssid: str):
    """Connect this computer to an (open) AP — NetworkManager required."""
    subprocess.run(["nmcli", "device", "wifi", "connect", ssid], check=True,
                   capture_output=True, text=True, timeout=30)


def current_connection():
    try:
        return subprocess.run(["nmcli", "-t", "-f", "NAME", "connection", "show", "--active"],
                              capture_output=True, text=True, timeout=10).stdout.splitlines()[0]
    except Exception:
        return None


def reconnect(name: str):
    if name:
        subprocess.run(["nmcli", "connection", "up", name], capture_output=True, timeout=30)
