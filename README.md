# 💡 YeeLume

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org)
[![Qt](https://img.shields.io/badge/UI-PySide6%2FQt%20Quick-green.svg)](https://doc.qt.io)
[![Platform](https://img.shields.io/badge/platform-Linux-lightgrey.svg)](https://kde.org/plasma-desktop)

Desktop app + CLI to control **Yeelight** lamps on your LAN. auto-discovery, rooms, color wheel, brightness, color temperature.

![bulbs](screenshots/bulbs.png)


## Install

**Option A — AppImage (no deps to install):**

```bash
# download build/YeeLume-x86_64.AppImage from this repo (or GitHub Releases), then:
chmod +x YeeLume-x86_64.AppImage && ./YeeLume-x86_64.AppImage
# or build it yourself:
git clone git@github.com:Valentin-Anfossi/YeeLume.git && cd YeeLume
./tools/build_appimage.sh      # -> build/YeeLume-x86_64.AppImage
```

Bundles PySide6 + Qt6 + QML modules; needs only system `python3` and glibc >= build host.

**Option B — from source (integrates into your desktop menu):**

```bash
git clone git@github.com:Valentin-Anfossi/YeeLume.git
cd YeeLume && ./install.sh    # deps (pacman/apt/dnf/zypper/pip) + menu entry + icon + CLI symlink
```

## Run

```bash
python3 yeelume_qml.py        # GUI app (or launch "YeeLume" from the menu / the AppImage)
./yeelume discover            # CLI: scan network
./yeelume on 192.168.1.40    # CLI: power / bright 80 / rgb 255 128 0 / ct 4000 / flow ...
```

## Discovery & lamp identity

Discovery combines **SSDP (UDP 1982)** and the TCP control port **55443**. Each lamp keeps its local `id` for scenes and saves the real hardware **`yeelight_id`** in `~/.config/yeelume/config.json`. On rediscovery, YeeLume matches that hardware ID first and updates the lamp's IP and rooms, even when names are duplicated. Legacy configs fall back to IP only; names are never used for migration. Contradictory IDs are reported instead of being merged automatically. Set `YEELUME_SSDP_TIMEOUT=0` to disable SSDP during tests.

## Yeelight setup (required, once per lamp)

In the official **Yeelight Android/iOS app**, open each lamp → settings → enable **"Local control" / "Contrôle local"** (LAN mode). Without it, the lamp only answers to Yeelight's cloud and YeeLume won't see it on the network.

No access to the app? Pair the lamp **locally** instead (see below) — YeeLume's wizard does it without any account.

## Local pairing (no official app / no account needed)

YeeLume can pair a lamp **entirely locally** — useful if you don't have access to the
Yeelight app or its cloud account (shared lamp, second-hand bulb, no phone handy…).

⚠️ **Local pairing and cloud pairing are mutually exclusive** (on most firmwares):
a locally-paired lamp is controlled only over your LAN (it is *not* bound to any
Yeelight cloud account), and a cloud-paired lamp may refuse local commands unless
LAN Control is enabled. Pick one mode per lamp.

A reset lamp broadcasts an open AP `yeelink-light-*` (reset = 5× on/off). Fully local, via miIO (UDP 54321):

In the GUI: **＋ Add a lamp** button (bulbs tab) opens a wizard that does all of this for you.

Or from the CLI:

```bash
yeelume aps                                  # list setup-mode APs
yeelume join-ap yeelink-light-colorX_miap1234   # connect this PC to the lamp's AP (nmcli)
yeelume onboard "MyWifi" --psk "***" --reconnect "MyWifi"
#   → reads the lamp token, saves it 0600 in ~/.config/yeelume/tokens/,
#     sends set_ps cfg_lan_ctrl=1 (LAN Control ON) + miIO.config_router (your WiFi)
yeelume discover                             # the lamp now shows up on your network
yeelume lanctl 192.168.1.50 on --device-id <hex>   # toggle LAN control later
```

Config: `~/.config/yeelume/config.json` (lamps, rooms, language). Tests: `cd tests && python3 harness_identity.py && python3 harness_rooms.py && python3 harness_provision.py`.

## Credits

YeeLume's local pairing / miIO code is inspired by and draws on these projects:

- [beninhos/yeelight-onboard](https://github.com/beninhos/yeelight-onboard) — softAP provisioning flow, token-from-handshake trick, `set_ps cfg_lan_ctrl` to enable LAN Control
- [rytilahti/python-miio](https://github.com/rytilahti/python-miio) — miIO protocol reference (packet format, AES-128-CBC key/iv derivation, **device-clock ts + 1s** detail)
- [gerickt/Yeelight_Liberator](https://github.com/gerickt/Yeelight_Liberator) — offline provisioning research
- [CendaL/yeelight-ctl](https://github.com/CendaL/yeelight-ctl) — WiFi onboarding + token extraction
- [Yeelight Inter-Operation Specification (PDF)](https://www.yeelight.com/download/Yeelight_Inter-Operation_Spec.pdf) — official LAN JSON-RPC API (TCP 55443)
- [AppImageKit](https://github.com/AppImage/AppImageKit) + [linuxdeploy](https://github.com/linuxdeploy/linuxdeploy) — AppImage packaging

MIT
