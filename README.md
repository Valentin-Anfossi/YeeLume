# 💡 YeeLume

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org)
[![Qt](https://img.shields.io/badge/UI-PySide6%2FQt%20Quick-green.svg)](https://doc.qt.io)
[![Platform](https://img.shields.io/badge/platform-Linux-lightgrey.svg)](https://kde.org/plasma-desktop)

Desktop app + CLI to control **Yeelight** lamps on your LAN. Bilingual EN/FR, auto-discovery, rooms, color wheel, brightness, color temperature (emulated on strips).

![bulbs](screenshots/bulbs.png)

## Yeelight setup (required, once per lamp)

In the official **Yeelight Android/iOS app**, open each lamp → settings → enable **"Local control" / "Contrôle local"** (LAN mode). Without it, the lamp only answers to Yeelight's cloud and YeeLume won't see it on the network.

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
python3 yeelight_qml.py        # GUI app (or launch "YeeLume" from the menu / the AppImage)
./yeelight discover            # CLI: scan network
./yeelight on 192.168.1.40    # CLI: power / bright 80 / rgb 255 128 0 / ct 4000 / flow ...
```

Config: `~/.config/yeelight-kde/config.json` (lamps, rooms, language). Tests with a mock server: `cd tests && python3 harness_rooms.py`.

MIT
