# Lights

[← Documentation index](../README.md#documentation)

## Components

- `yeelume_core/protocol.py`: `Bulb` implements persistent Yeelight JSON-RPC connections and high-level methods such as `power`, `bright`, `rgb`, `hsv`, `ct`, `flow`, `scene_color`, `scene_flow` and `delayoff`.
- `yeelume_desktop/lights.py`: `LightController` builds manual commands and optimistic state updates.
- `yeelume_desktop/arbiter.py`: serializes generations, pending commands and native-flow ownership.
- `qml/LightPanel.qml`: lamp details, power, brightness, CT/RGB controls and delay-off.
- `qml/ColorWheel.qml`: HSV color picker; the wheel image is cached by `yeelume_desktop/app.py`.

## Command path

```text
LightPanel -> Backend slot -> LightController -> Backend._send
           -> worker -> Bulb.call -> rate limiter -> TCP socket
```

The UI can update optimistically, but a failed current command restores the previous properties. A stale worker is not allowed to overwrite a newer command.

## Behavior to preserve

- Manual commands send the **complete displayed state**: power, brightness, selected mode and its value. Switching CT/RGB must not erase the other stored color value.
- CT is clamped to 1700–6500 K and brightness to 1–100. Strip models emulate CT with RGB using the shared `+1000 K` offset.
- Native `set_scene` flows are preferred when appropriate. Fallback to `start_cf` is limited to unsupported-method/parameter errors; quota, timeout and network errors must not cause a command burst.
- Pending anti-reclick state is per lamp and per command key. Other controls remain usable while one command is pending.
- `effect` and `duration` come from the configuration (`smooth`/`sudden`, milliseconds).

## Tests

- [light card](../tests/harness_light_card.py)
- [full-state commands](../tests/harness_full_state.py)
- [native flows](../tests/harness_native_flow.py)
- [pending commands](../tests/harness_pending.py)
- [CT and strips](../tests/harness_ct.py)

See [testing](testing.md) for the headless test setup.
