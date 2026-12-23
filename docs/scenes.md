# Scenes and flows

[← Documentation index](../README.md#documentation)

## Components

- `yeelume_desktop/scene_store.py`: `SceneStore` handles scene CRUD, name validation, normalization and persistence.
- `yeelume_desktop/scene_runner.py`: `SceneRunner` resolves targets, applies scenes and coordinates timed steps.
- `yeelume_desktop/arbiter.py`: `CommandArbiter` owns scene/manual generations, stop tokens and native-flow locks.
- `qml/ScenePanel.qml`: scene list editor, target/mode selection, preset values and timed steps.
- `qml/Sidebar.qml`: scene list and scene-manager navigation.

## Data model

Scenes are stored in `config.json` under `scenes`. The current normalization version is **3** (`SCENE_VERSION`). A scene has an opaque local ID, name, target, mode, preset/playback data and, for timed scenes, ordered steps.

Targets are `room` or `light`. They are resolved when Apply runs, so a room’s current membership is used instead of a stale snapshot. Step delays are bounded to **1000–60000 ms**. Playback supports Hold and Repeat; older Simple/Timed fields are normalized by `yeelume_core/config.py`.

## Execution rules

1. `SceneStore` saves a validated draft without allowing its identity to change.
2. `SceneRunner` resolves the target and starts a new scene generation.
3. Manual commands and newer scene runs invalidate older workers through `CommandArbiter`.
4. Timed steps use the same full-state/native-flow paths as manual light commands.
5. Stop invalidates the scene generation and any owned native flow; late workers cannot restart or overwrite newer state.

The UI exposes Preset and Timed editing. Active scene IDs are refreshed through `sceneRuntimeChanged`.

## Tests

- [scene store](../tests/harness_scene_store.py)
- [timed steps](../tests/harness_steps.py)
- [native flows](../tests/harness_native_flow.py)
- [full-state behavior](../tests/harness_full_state.py)

Related: [lights](lights.md), [rooms](rooms.md), [configuration](configuration.md).
