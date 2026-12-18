# 💡 YeeLume

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org)
[![Qt](https://img.shields.io/badge/UI-PySide6%2FQt%20Quick-green.svg)](https://doc.qt.io)
[![Platform](https://img.shields.io/badge/platform-Linux-lightgrey.svg)](https://kde.org/plasma-desktop)

Desktop app + CLI to control **Yeelight** lamps on your LAN. Bilingual EN/FR, auto-discovery, rooms, color wheel, brightness, color temperature (emulated on strips).

![bulbs](screenshots/bulbs.png)
## Install

```bash
git clone git@github.com:Valentin-Anfossi/YeeLume.git
cd YeeLume && ./install.sh    # deps (pacman/apt/dnf/zypper/pip) + menu entry + icon + CLI symlink
```

## Run

```bash
python3 yeelight_qml.py        # GUI app
./yeelight discover            # CLI: scan network
./yeelight on 192.168.1.40    # CLI: power / bright 80 / rgb 255 128 0 / ct 4000 / flow ...
```

## AppImage (portable binary)

```bash
./tools/build_appimage.sh      # -> build/YeeLume-x86_64.AppImage
chmod +x build/YeeLume-x86_64.AppImage && ./build/YeeLume-x86_64.AppImage
```

Bundles PySide6 + Qt6 + QML modules; needs only system `python3` and glibc >= build host.

Config: `~/.config/yeelight-kde/config.json` (lamps, rooms, language). Tests with a mock server: `cd tests && python3 harness_rooms.py`.

MIT
