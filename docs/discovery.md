# Discovery and lamp identity

[← Documentation index](../README.md#documentation)

## Discovery

`yeelume_core/discovery.py` combines two mechanisms:

- **SSDP** on UDP 1982 / multicast `239.255.255.250`, which supplies metadata and the real Yeelight hardware ID.
- **TCP probing** on port 55443, which remains the fallback when multicast is unavailable or filtered.

`discover()` merges the results and probes the hosts. `default_subnets()` uses `YEELUME_SUBNETS` when set, otherwise derives `/24` networks from local IPv4 addresses. `YEELUME_SSDP_TIMEOUT=0` disables SSDP, which is useful for deterministic tests.

## Identity and reconciliation

Two identifiers must not be confused:

- `bulbs[].id`: YeeLume’s opaque local ID, used by scenes and rooms.
- `bulbs[].yeelight_id`: the normalized hardware ID reported by SSDP.

`reconcile_bulbs()` matches hardware ID first, then uses IP only as a fallback for older configs. Names are never sufficient to migrate a lamp. Missing lamps remain in the config as offline entries. Contradictory IDs, duplicate config identities and IP collisions are returned as conflicts instead of being merged silently.

When an IP changes, the reconciliation updates the lamp entry and the host lists in rooms. Repeated discovery is intended to be idempotent.

## Configuration and tests

Discovery results are saved through `save_config()` in the [v2 configuration](configuration.md). The desktop Backend runs discovery in a worker and publishes status/results through its UI queue.

- [identity and reconciliation tests](../tests/harness_identity.py)
- [path and clean-slate tests](../tests/harness_paths.py)
- [TCP mock](../tests/mock_yeelume.py)

Related: [lights](lights.md), [rooms](rooms.md), [CLI](cli.md).
