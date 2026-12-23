# Tests and mocks

[← Documentation index](../README.md#documentation)

## Validated harness suite

The harnesses are standalone Python scripts, not a pytest suite. Run the validated set sequentially from `tests/` so mock servers and config files do not interfere with one another:

```bash
cd tests
set -e
export QT_QPA_PLATFORM=offscreen
export YEELUME_SSDP_TIMEOUT=0
export YEELUME_SUBNETS=127.0.0.0/30
for test in \
  harness_paths.py harness_identity.py harness_provision.py \
  harness_full_state.py harness_native_flow.py harness_pending.py \
  harness_steps.py harness_diagnostic.py harness_light_card.py \
  harness_ct.py harness_room_controller.py harness_scene_store.py \
  harness_wizard.py
do
  python3 "$test"
done
```

| Area | Harnesses |
| --- | --- |
| Paths, identity and provisioning | `harness_paths.py`, `harness_identity.py`, `harness_provision.py` |
| Manual commands and flows | `harness_full_state.py`, `harness_native_flow.py`, `harness_pending.py`, `harness_ct.py` |
| Scenes and rooms | `harness_steps.py`, `harness_scene_store.py`, `harness_room_controller.py` |
| QML and diagnostics | `harness_diagnostic.py`, `harness_light_card.py` |
| Provisioning UI workflow | `harness_wizard.py` |

`mock_yeelume.py` provides local TCP Yeelight lamps. `mock_miio.py` provides the UDP miIO provisioning peer. Tests use temporary config/token directories where possible; restore `tests/yl-mock-config.json` after manual harness runs that modify it.

For a headless application smoke test from the repository root:

```bash
YEELUME_CONFIG_DIR="$(mktemp -d)" \
QT_QPA_PLATFORM=offscreen YEELUME_SSDP_TIMEOUT=0 \
YEELUME_SUBNETS=127.0.0.0/30 \
python3 yeelume_qml.py --smoke-test
```

## Known legacy test

`harness_rooms.py` is an older manual scenario and is **not** part of the validated suite: it calls `Backend.setMaxBright`, which does not exist. Do not report it as a passing regression test without first repairing that scenario. Other older `harness*.py` files are diagnostic/manual tools unless listed above.

See [packaging](packaging.md) for the packaged smoke-test layout.
