# Rooms

[← Documentation index](../README.md#documentation)

## Responsibility

`yeelume_desktop/rooms.py` contains `RoomController`. It owns room persistence and room-wide commands; `Backend` exposes the corresponding QML slots.

A room stores an opaque local `id`, a display `name`, an `emoji` and a `bulbs` list of host/IP strings. The local ID is distinct from the Yeelight hardware ID described in [discovery](discovery.md).

## UI

- `qml/Sidebar.qml`: room list, creation and scene-manager entry points.
- `qml/RoomPanel.qml`: selected room, power/brightness/CT/color controls and quick colors.
- `qml/RoomDialog.qml`: create/edit name, emoji and member lamps.
- `qml/RoomDeleteDialog.qml`: confirmation before deletion.

`main.qml` keeps the selected room and dialog draft state. `RoomDialog.setName()` is the explicit interface used when opening the editor.

## Commands and persistence

`createRoom`, `updateRoom` and `deleteRoom` load, modify and save the shared JSON config. Empty names are rejected; creation reports duplicate names. `updateRoom` also supports the existing upsert behavior when the old name is not found.

`roomSetPower`, `roomSetBrightness`, `roomSetColor`, `roomSetCt` and `roomSetFlow` resolve the room’s current hosts, find their model rows and delegate each operation to `LightController`. Offline/unknown rows are skipped. Room membership is therefore read at command time rather than cached indefinitely.

When discovery migrates a lamp IP, reconciliation updates the corresponding room host lists as described in [discovery](discovery.md).

## Tests

- [room controller and Backend wrappers](../tests/harness_room_controller.py)
- [room/scenes configuration](../tests/harness_scene_store.py)

The older `harness_rooms.py` is a manual legacy scenario and is not part of the validated suite; see [testing](testing.md#known-legacy-test).
