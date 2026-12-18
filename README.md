# 💡 YeeLume

Desktop app (Linux / KDE Plasma) to control **Yeelight** smart lamps on your local network — plus a CLI for scripts.

Bilingual UI **English / Français** (default: English), auto-discovery, rooms, color wheel, brightness, color temperature (emulated as RGB on strips that don't support CT natively).

![YeeLume — bulbs](screenshots/bulbs.png)
![YeeLume — rooms](screenshots/rooms.png)
![YeeLume — settings](screenshots/settings.png)

## Requirements

- Python 3.10+
- `PySide6` (GUI app)
- Yeelight lamps on the same LAN (TCP port **55443**, JSON-RPC protocol)

```bash
pip install PySide6
```

## Run the app

```bash
python3 yeelight_qml.py
```

A `.desktop` launcher can be installed (shows up as **YeeLume** in the KDE menu):

```ini
[Desktop Entry]
Type=Application
Name=YeeLume
Exec=/usr/bin/python3 /path/to/YeeLume/yeelight_qml.py
Icon=/path/to/icon.png
Terminal=false
Categories=Utility;Qt;
```

## CLI

```bash
./yeelight discover            # scan the network
./yeelight list                # known + online lamps
./yeelight on 192.168.1.40     # power on/off/toggle a lamp
./yeelight off 192.168.1.40
./yeelight bright 192.168.1.40 80
./yeelight rgb 192.168.1.40 255 128 0
./yeelight hsv 192.168.1.40 200 100 100
./yeelight ct 192.168.1.40 4000     # color temperature in Kelvin
./yeelight flow 192.168.1.40       # start/stop disco flow
./yeelight flow-stop 192.168.1.40
./yeelight watch 192.168.1.40      # live property notifications
```

## Features

- **Auto-discovery** of lamps on `192.168.1.0/24` (configurable subnet), with retry
- **Rooms**: group lamps (emoji + name), apply power / brightness / temperature / color / flow to the whole room
- **Rename** lamps (persisted), offline lamps kept in memory
- **Color wheel**, quick colors, brightness slider, Kelvin slider
  - Strips without native CT (e.g. `strip6`) get an **emulated temperature** (Kelvin → RGB)
- **Settings** mode (⚙️ bottom-left): language (EN/FR), more categories coming
- Status messages localized in the current language

## Configuration

Config file: `~/.config/yeelight-kde/config.json`

```json
{
  "bulbs":  [{"ip": "192.168.1.40", "name": "Desk"}],
  "rooms":  [{"name": "Bedroom", "emoji": "🛏️", "bulbs": ["192.168.1.40"]}],
  "subnets": "auto",
  "effect": "smooth",
  "duration": 400,
  "language": "en"
}
```

## Project layout

```
YeeLume/
├── yeelight.py        # library: Bulb, discovery, JSON-RPC over TCP 55443
├── yeelight           # CLI (symlink-friendly executable)
├── yeelight_qml.py    # GUI backend (PySide6, signals marshalled to the Qt main thread)
├── qml/
│   ├── main.qml       # the whole UI
│   └── ColorWheel.qml # color wheel (pre-rendered PNG, no per-pixel Canvas repaint)
├── tests/             # mock Yeelight server (127.0.0.1/2/3) + harnesses
└── screenshots/
```

## Tests

A mock Yeelight server emulates 3 lamp models (`color`, `colora`, `strip6`) on localhost:

```bash
cd tests
python3 harness_rooms.py     # rooms + rename against the mock
python3 harness_ct.py        # color temperature / emulation
```

GUI smoke test against the real network:

```bash
python3 yeelight_qml.py --smoke-test
```

## Protocol notes

Yeelight JSON-RPC over TCP 55443, one JSON request per line (`\r\n`). Responses are matched by `id`; the lamp also pushes `{"method":"props","params":{...}}` notifications. Supported here: `get_prop`, `set_power`, `set_bright`, `set_rgb`, `set_hsv`, `set_ct_abx`, `start_cf` / `stop_cf`.

## License

MIT
