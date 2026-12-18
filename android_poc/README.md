# 📱 YeeLume Android POC (Kivy)

Preuve de concept mobile : la logique (`controller.py`, pur Python) réutilise
**100 % de la lib YeeLume** (`yeelight.py` — protocole 55443). L'UI est en Kivy.

## Test rapide en desktop

```bash
pip install kivy
python3 main.py        # ouvre une fenêtre avec la liste des lampes + scan
```

## Build APK (Android)

```bash
pip install buildozer kivy
cd android_poc
buildozer android debug deploy run    # branche un tel en USB (adb) et lance
# ou juste: buildozer android debug   → bin/yeelume-0.1-arm64-v8a-debug.apk
```

## Ce qui marche déjà dans le POC

- Scan du LAN (discovery UDP/sonde TCP) → liste des lampes
- On/off (switch) + luminosité (slider)
- Persistance dans la config (comme la desktop app)

## TODO Android (vrai port)

- Remplacer le scan par un **foreground service** pour surveiller en arrière-plan
- Provisioning softAP : sur Android on ne peut pas changer de WiFi programmatiquement
  → guider l'utilisateur dans les réglages WiFi (connecter `yeelink-*` à la main),
  puis `controller` fait le handshake miIO + `set_ps cfg_lan_ctrl=1` + `config_router`
- Icône/launcher, thème sombre, traductions EN/FR (mêmes clés que la desktop)
