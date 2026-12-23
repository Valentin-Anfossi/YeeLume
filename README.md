# YeeLume

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org)
[![Qt](https://img.shields.io/badge/UI-PySide6%2FQt%20Quick-green.svg)](https://doc.qt.io)
[![Platform](https://img.shields.io/badge/platform-Linux-lightgrey.svg)](https://kde.org/plasma-desktop)

Desktop app + CLI to control **Yeelight** lamps on your LAN: discovery, rooms, scenes, color wheel, brightness and color temperature.

## Quick start

### AppImage

```bash
# Build from a checkout (requires python3, PySide6 and curl):
./tools/build_appimage.sh
chmod +x build/YeeLume-x86_64.AppImage
./build/YeeLume-x86_64.AppImage
```

The AppImage bundles PySide6, Qt6 and the QML modules. See [packaging](docs/packaging.md) for dependencies and platform notes.

### From source

```bash
git clone git@github.com:Valentin-Anfossi/YeeLume.git
cd YeeLume
./install.sh                 # dependencies, menu entry, icon and CLI symlink
python3 yeelume_qml.py       # GUI
./yeelume discover           # scan and save lamps
./yeelume list               # show lamp state
```

Yeelight **Local control / LAN mode** must be enabled on each lamp. See [provisioning](docs/provisioning.md) for the official-app and local soft-AP setup paths.

## Architecture

```text
qml/                 Qt Quick components and shared UI state
  -> yeelume_qml.py  Backend: QML slots, signals and worker dispatch
  -> yeelume_desktop/ models and feature controllers
  -> yeelume_core/   Yeelight protocol, discovery, identity and config
  -> Yeelight lamps  SSDP discovery + JSON-RPC over TCP 55443
```

- `yeelume_core/` contains the network and persistence services.
- `yeelume_desktop/` contains the Qt model, bootstrap and feature controllers.
- `qml/main.qml` coordinates shared state; reusable panels and dialogs live beside it.
- `yeelume` is the CLI. `yeelume.py` is a compatibility facade for older imports.

Network work runs in workers. Workers publish to a queue; only the Qt thread emits UI signals. See [architecture](docs/architecture.md) for the request lifecycle and source map.

## Documentation

| Topic | Document |
| --- | --- |
| Architecture and source map | [docs/architecture.md](docs/architecture.md) |
| Lights and manual commands | [docs/lights.md](docs/lights.md) |
| Rooms | [docs/rooms.md](docs/rooms.md) |
| Scenes and flows | [docs/scenes.md](docs/scenes.md) |
| Discovery and lamp identity | [docs/discovery.md](docs/discovery.md) |
| Configuration and paths | [docs/configuration.md](docs/configuration.md) |
| Provisioning and LAN control | [docs/provisioning.md](docs/provisioning.md) |
| Diagnostics | [docs/diagnostics.md](docs/diagnostics.md) |
| QML UI | [docs/ui.md](docs/ui.md) |
| CLI | [docs/cli.md](docs/cli.md) |
| Tests and mocks | [docs/testing.md](docs/testing.md) |
| Installation and AppImage | [docs/packaging.md](docs/packaging.md) |
| Credits and references | [docs/credits.md](docs/credits.md) |

## License

MIT — see [LICENSE](LICENSE).
