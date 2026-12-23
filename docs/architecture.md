# Architecture

[← Documentation index](../README.md#documentation)

## Layers

YeeLume is split by responsibility rather than by file size:

| Layer | Responsibility |
| --- | --- |
| `qml/` | Qt Quick views, shared UI state and user interactions. |
| `yeelume_qml.py` | `Backend` QObject: QML slots/signals, worker dispatch and compatibility wrappers. |
| `yeelume_desktop/` | Qt bootstrap, list model and feature controllers. |
| `yeelume_core/` | Yeelight protocol, discovery, identity, configuration and colour helpers. |
| `yeelume` | Command-line client using the same core services. |

## Request lifecycle

```text
QML control
  -> Backend slot
  -> feature controller (lights, rooms, scenes, diagnostics, provisioning)
  -> Backend._send / worker pool
  -> yeelume_core.protocol.Bulb
  -> persistent JSON-RPC socket on TCP 55443
```

Responses and lamp notifications travel back through `Bulb` listeners. Workers put events on `Backend._notify_q`; the Qt thread drains that queue and emits model or QML signals. **No network I/O and no Qt signal emission from worker threads.**

`CommandArbiter` owns manual/scene generations, pending-command deadlines and per-lamp flow locks. This prevents an old worker from overwriting a newer manual command or stopping a newer flow.

## Source map

| Path | Main responsibility |
| --- | --- |
| `yeelume_core/protocol.py` | `Bulb`, JSON-RPC calls, persistent sockets, rate limiting and cancellation. |
| `yeelume_core/discovery.py` | SSDP/TCP discovery and identity reconciliation. |
| `yeelume_core/config.py` | Defaults, scene/config normalization and JSON persistence. |
| `yeelume_core/identity.py` | Local IDs and normalized Yeelight hardware IDs. |
| `yeelume_core/paths.py` | Shared v2 config and token paths. |
| `yeelume_desktop/app.py` | Qt application bootstrap, palette, wheel cache and smoke test. |
| `yeelume_desktop/models.py` | `BulbModel` and its QML roles. |
| `yeelume_desktop/lights.py` | Manual full-state command construction. |
| `yeelume_desktop/rooms.py` | Room CRUD and room-wide commands. |
| `yeelume_desktop/scene_store.py` | Scene CRUD, validation and persistence. |
| `yeelume_desktop/scene_runner.py` | Scene targets, execution and timed steps. |
| `yeelume_desktop/arbiter.py` | Command generations, pending commands and flow tracking. |
| `yeelume_desktop/diagnostics.py` | Traced raw JSON-RPC diagnostics. |
| `yeelume_desktop/provisioning.py` | Soft-AP provisioning workers and UI events. |
| `qml/main.qml` | Shared state, JavaScript coordinators and component wiring. |

## Current compatibility boundaries

`yeelume.py` re-exports the core API for older callers and keeps the legacy config-path overrides working. `Backend` also retains temporary delegates and aliases for existing harnesses. These are compatibility boundaries, not additional business logic; new code should depend on the focused core or desktop modules where practical.

The `v2` configuration namespace is a clean slate: old config and token files are ignored, not migrated or deleted. See [configuration](configuration.md).
