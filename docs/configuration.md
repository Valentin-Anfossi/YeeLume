# Configuration and paths

[← Documentation index](../README.md#documentation)

## Files

`yeelume_core/paths.py` is the single source for config and token locations:

| Purpose | Default location |
| --- | --- |
| Main config | `~/.config/yeelume/v2/config.json` |
| Provisioning tokens | `~/.config/yeelume/v2/tokens/` |

`XDG_CONFIG_HOME` is honored when set. If the preferred directory is not writable, the path helper tries the next candidate, including a cwd-local `.yeelume-config/v2` fallback. `YEELUME_CONFIG_DIR` overrides the whole config directory for tests or portable setups.

The **v2 namespace is a clean slate**. Files from older versions are ignored, not migrated or deleted. New tokens are still stored for `lanctl`; see [provisioning](provisioning.md).

## Main config

`yeelume_core/config.py` defines the defaults and normalization for:

- `bulbs`: host/IP, local ID, optional hardware `yeelight_id`, name and properties.
- `rooms`: local ID, name, emoji and member hosts.
- `scenes`: normalized scene v3 data.
- `subnets`: `auto` or an explicit list.
- `effect`: `smooth` or `sudden`.
- `duration`: transition time in milliseconds.
- `language`: UI language.

`load_config()` merges defaults and normalizes old records. `save_config()` normalizes before writing indented UTF-8 JSON. The compatibility wrappers in `yeelume.py` preserve the old module-level `CONFIG_DIR`/`CONFIG_PATH` overrides used by existing harnesses.

## Environment variables

| Variable | Effect |
| --- | --- |
| `YEELUME_CONFIG_DIR` | Override config and token directory. |
| `YEELUME_SUBNETS` | Comma-separated discovery subnets. |
| `YEELUME_SSDP_TIMEOUT` | SSDP listen timeout; `0` disables SSDP. |
| `YEELUME_COMMAND_INTERVAL_SECONDS` | Per-lamp command interval; `0` disables waiting for tests. |
| `YEELIGHT_HB` | Enable the desktop heartbeat diagnostic when set. |

Do not commit real config or token files. Tokens are private credentials and are written with mode `0600`.
