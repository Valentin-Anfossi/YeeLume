# QML user interface

[← Documentation index](../README.md#documentation)

## Organization

`qml/main.qml` is the coordination root. It owns shared properties, JavaScript coordinators, backend `Connections` and component instances. Visual code is split into focused files:

| Area | Files |
| --- | --- |
| Application chrome | `AppHeader.qml`, `AppTitle.qml`, `Sidebar.qml` |
| Lamp editing | `LightPanel.qml`, `ColorWheel.qml` |
| Rooms | `RoomPanel.qml`, `RoomDialog.qml`, `RoomDeleteDialog.qml` |
| Scenes | `ScenePanel.qml` |
| Settings | `SettingsPanel.qml`, `GeneralSettings.qml`, `AdvancedSettings.qml`, `DiagnosticPanel.qml`, `AboutPanel.qml` |
| Provisioning | `ProvDialog.qml` |

`yeelume_desktop/app.py` creates the Qt application, sets the Fusion style, palette and icon, exposes `backend` and `wheelImage` to QML, and loads `main.qml`. `yeelume_desktop/models.py` exposes lamp rows through `BulbModel`.

## Component boundaries

Components receive explicit dependencies instead of relying on IDs from their parent:

- most panels/dialogs use `app` for shared UI state and `backendApi` for backend calls;
- `SettingsPanel` uses `appRoot` and `backendService` to forward those dependencies to its children;
- `Sidebar` emits `addLampRequested`, which `main.qml` connects to `provDialog.open()`;
- `LightPanel` exposes the controls still driven by `main.qml` through named `property var` references.

Existing QML `id` values and test-facing `objectName` values are part of the compatibility surface. Keep them stable when editing a component.

## Threading and rendering

The UI thread owns Qt signals and model updates. Workers communicate through `Backend._notify_q`; see [architecture](architecture.md). The HSV wheel is pre-rendered once and cached as `~/.cache/yeelume/wheel.png` to avoid expensive Canvas repainting on the UI thread.

Translations live in `yeelume_desktop/translations.py`; shared color and constant helpers live in `yeelume_desktop/colors.py` and `constants.py`.
