# Provisioning and LAN control

[← Documentation index](../README.md#documentation)

## Enable normal LAN control

In the official **Yeelight Android/iOS app**, open each lamp’s settings and enable **Local control / Contrôle local** (LAN mode). Without it, the lamp may only be controllable through Yeelight’s cloud and will not answer YeeLume on the LAN.

Local pairing and cloud pairing are mutually exclusive on most firmwares. Choose the appropriate mode before provisioning a lamp.

## Local soft-AP flow

A factory-reset lamp broadcasts an open `yeelink-light-*` access point (typically after five on/off cycles). YeeLume can provision it without a Yeelight account:

1. Scan for the lamp AP and connect the computer to it with NetworkManager/`nmcli`.
2. Perform the miIO handshake and save the device token.
3. Enable `cfg_lan_ctrl=1` and send the home WiFi credentials with `miIO.config_router`.
4. Reconnect the computer to its previous WiFi and run discovery again.

The GUI implements this in `qml/ProvDialog.qml` and `yeelume_desktop/provisioning.py`. `ProvisioningController` runs blocking work in daemon workers and publishes `prov*` events through the UI queue. It attempts to restore the previous connection and rescan after both success and failure.

The CLI exposes the same building blocks:

```bash
./yeelume aps
./yeelume join-ap yeelink-light-colorX_miap1234
./yeelume onboard "HomeWifi" --psk "secret" \
  --join yeelink-light-colorX_miap1234 --reconnect HomeWifi
./yeelume discover
./yeelume lanctl 192.168.1.50 on --device-id <hex>
```

`lanctl` accepts `--device-id` or `--token-file`. See [CLI](cli.md) for the general command syntax.

## Tokens

`provision.py` stores tokens as `yeelume-<device_id>.json` under the shared [v2 token directory](configuration.md#files), with filesystem mode `0600`. Token files are credentials: do not commit or share them.

## Tests and references

- [miIO provisioning tests](../tests/harness_provision.py)
- [desktop wizard tests](../tests/harness_wizard.py)
- [miIO mock](../tests/mock_miio.py)
- [Credits and external references](credits.md)
