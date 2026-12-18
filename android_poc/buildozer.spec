# Buildozer spec for the YeeLume Android POC.
# Usage:  pip install buildozer kivy
#         buildozer init   (if no spec)  →  buildozer android debug deploy run
# Requires: Android SDK + NDK (buildozer downloads the p4a toolchain on first run).

[app]
title = YeeLume
package.name = yeelume
package.domain = dev.yeelume
source.dir = .
# la lib (yeelume.py, miio*.py, provision.py) et l'icône sont copiées ici par build.sh
source.include_exts = py,png,jpg,kv,atlas,json
icon.filename = icon.png
version = 0.1
requirements = python3,kivy
# la lib yeelume.py + miio.py + miio_aes.py + controller.py sont embarquées via source.dir
orientation = portrait
fullscreen = 0

[android]
# permissions réseau + WiFi (scan LAN + provisioning)
android.permissions = INTERNET,ACCESS_NETWORK_STATE,ACCESS_WIFI_STATE,CHANGE_WIFI_STATE,ACCESS_FINE_LOCATION
# le scan du /24 depuis le tel Android fonctionne en WiFi normal
android.api = 34
android.minapi = 24
android.sdk = 34
android.ndk = 25b

[buildozer]
log_level = 2
warn_on_root = 1
