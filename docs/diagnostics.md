# Diagnostics

[← Documentation index](../README.md#documentation)

## Purpose

The diagnostic view sends a raw Yeelight JSON-RPC request and displays the exchange. It is intended for development and firmware troubleshooting, not as a sanitized or read-only console: a valid request can change the lamp state.

## Components

- `yeelume_desktop/diagnostics.py`: `DiagnosticController` validates requests, runs one diagnostic at a time and publishes timestamped events.
- `qml/DiagnosticPanel.qml`: lamp/preset selectors, editable method and JSON params, Send/Clear controls and the log view.
- `qml/main.qml`: owns the diagnostic draft, log list and busy state.

## Execution and tracing

The controller rejects invalid method names, non-array params, malformed/oversized JSON, offline lamps and concurrent runs. A diagnostic is a priority manual action: it stops the relevant scene/flow and takes a manual generation before sending.

Events include `local`, `out`, `in`, `error` and `done` directions. Each run has a generation/`diagnostic_id`; late events from an older run are ignored. Trace callbacks are observational and must not change network behavior.

Example params:

```json
["power", "bright", "color_mode", "ct", "rgb", "model", "fw_ver"]
```

## Tests

- [diagnostic controller and QML panel](../tests/harness_diagnostic.py)
- [raw TCP mock](../tests/mock_yeelume.py)

Related: [lights](lights.md), [architecture](architecture.md), [testing](testing.md).
