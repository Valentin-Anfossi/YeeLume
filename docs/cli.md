# Command-line interface

[← Documentation index](../README.md#documentation)

The executable `yeelume` uses the same core protocol, discovery and configuration services as the desktop app. Run `./yeelume --help` for the parser’s complete usage.

## Common commands

| Command | Purpose |
| --- | --- |
| `./yeelume discover` | Scan SSDP/TCP, reconcile identities and save lamps. |
| `./yeelume list [target]` | Show power, brightness, mode, RGB and CT state. |
| `./yeelume on [target]` / `off [target]` | Turn lamps on or off. |
| `./yeelume toggle [target]` | Toggle power. |
| `./yeelume bright <1-100> [target]` | Set brightness. |
| `./yeelume rgb <hex> [target]` | Set an RGB color, for example `FF8800`. |
| `./yeelume hsv <hue> <sat> [target]` | Set hue and saturation. |
| `./yeelume ct <kelvin> [target]` | Set white temperature. |
| `./yeelume flow <expression> [--count N] [target]` | Start a legacy color flow. |
| `./yeelume flow-stop [target]` | Stop a color flow. |
| `./yeelume watch [target]` | Print property notifications until Ctrl+C. |

`target` defaults to `all`. It can be an exact IP or a lamp name; name matching is case-insensitive. If no lamps are configured, commands that open lamps trigger discovery first.

Examples:

```bash
./yeelume on 192.168.1.40
./yeelume bright 60 Bureau
./yeelume rgb FF8800
./yeelume ct 3000
./yeelume flow "1000, 2, 5700, 100, 1000, 2, 16711680, 100"
```

Provisioning commands (`aps`, `join-ap`, `onboard`, `lanctl`) are documented in [provisioning](provisioning.md). Discovery and identity behavior is in [discovery](discovery.md).

`yeelume_tray.py` is the optional desktop tray client; it also uses the shared core API.
