# 📱 YeeLume Android POC (Kivy)

Preuve de concept mobile : la logique (`controller.py`, pur Python) réutilise
**100 % de la lib YeeLume** (`yeelume.py` — protocole 55443). L'UI est en Kivy.

## Test rapide en desktop

```bash
pip install kivy
python3 main.py        # ouvre une fenêtre avec la liste des lampes + scan
```

## Build APK (Android)

Prérequis une fois (user-local, rien en root) :

```bash
pip install --user --break-system-packages kivy buildozer cython
# JDK 17 + SDK dans ~/android-sdk (jdk/, cmdline-tools/latest/, platform-tools/,
#   platforms;android-34, build-tools;34.0.0) — téléchargements dl.google.com / adoptium
```

Build + deploy sur tel en USB (débogage USB ON, accepter la clé RSA) :

```bash
./build.sh android debug deploy run    # build l'APK, l'installe et la lance
# ou juste: ./build.sh android debug    → bin/*.apk
adb devices                             # le tel doit apparaître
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
