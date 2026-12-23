# Credits and references

[← Documentation index](../README.md#documentation)

YeeLume’s local pairing and miIO code is inspired by and draws on these projects:

- [beninhos/yeelight-onboard](https://github.com/beninhos/yeelight-onboard) — softAP provisioning flow, token-from-handshake trick and `set_ps cfg_lan_ctrl=1` to enable LAN Control.
- [rytilahti/python-miio](https://github.com/rytilahti/python-miio) — miIO protocol reference, including packet structure, AES-128-CBC key/IV derivation and the device-clock `ts` detail.
- [gerickt/Yeelight_Liberator](https://github.com/gerickt/Yeelight_Liberator) — offline provisioning research.
- [CendaL/yeelight-ctl](https://github.com/CendaL/yeelight-ctl) — WiFi onboarding and token extraction.
- [Yeelight Inter-Operation Specification](https://www.yeelight.com/download/Yeelight_Inter-Operation_Spec.pdf) — official LAN JSON-RPC API (TCP 55443).
- [AppImageKit](https://github.com/AppImage/AppImageKit) and [linuxdeploy](https://github.com/linuxdeploy/linuxdeploy) — AppImage packaging.

YeeLume is distributed under the [MIT license](../LICENSE).
