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

## Test sur émulateur Android (plus simple que le USB)

Prérequis : KVM accessible (`/dev/kvm`) + SDK dans `~/android-sdk`.

```bash
# une fois : télécharger l'émulateur + une image x86_64
sdkmanager --sdk_root=$HOME/android-sdk "emulator" "system-images;android-34;default;x86_64"
# AVD minimal (ou Android Studio > Device Manager)
mkdir -p ~/.android/avd/emu.avd
# ~/.android/avd/emu.ini + emu.avd/config.ini pointant sur
#   image.sysdir.1=system-images/android-34/default/x86_64/
# lancer headless (pas besoin d'écran) :
$HOME/android-sdk/emulator/emulator -avd emu -no-window -no-audio -no-boot-anim \
    -gpu swiftshader_indirect -accel on &
# ou avec fenêtre (pour cliquer) : retirer -no-window
# NOTE : avec une peau 1080x2400 la fenêtre SDL de Kivy peut rester letterboxée ;
#   un AVD en 540x1200 (hw.lcd.width/height/density=240) plein écran marche bien.
adb wait-for-device shell getprop sys.boot_completed   # attendre "1"

# build (x86_64 est dans android.archs) puis install sur l'émulateur :
./build.sh android debug
adb -s emulator-5554 install -r bin/yeelume-0.1-*debug.apk
# lancer avec le vrai sous-réseau LAN (l'émulateur est en NAT 10.0.2.x,
# il atteint le LAN du host directement, mais son /24 local est 10.0.2.0/24) :
adb -s emulator-5554 shell "YEELUME_SUBNETS=192.168.1.0/24 am start -n dev.yeelume.yeelume/org.kivy.android.PythonActivity"
adb -s emulator-5554 logcat | grep "python  :"
adb -s emulator-5554 shell screencap -p /sdcard/s.png && adb -s emulator-5554 pull /sdcard/s.png .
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
