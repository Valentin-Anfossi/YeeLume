#!/usr/bin/env bash
# Prépare et build le POC Android (Kivy) -> APK, et optionally deploy+run sur tel USB.
# Prérequis (une fois) :
#   pip install --user --break-system-packages kivy buildozer cython
#   SDK Android user-local dans ~/android-sdk (jdk, cmdline-tools, platform-tools,
#   platforms;android-34, build-tools;34.0.0) — voir android_poc/README.md
#   tel en USB avec "Débogage USB" ON, accepter la clé RSA.
set -euo pipefail
cd "$(dirname "$0")"

# le packaging buildozer n'embarque que source.dir : on copie la lib depuis la racine
cp -f ../yeelume.py ../miio.py ../miio_aes.py ../provision.py .
cp -f ../assets/icon.png icon.png

export JAVA_HOME="$HOME/android-sdk/jdk"
export ANDROID_HOME="$HOME/android-sdk"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$HOME/.local/bin:$PATH"

buildozer "$@"   # ex: buildozer android debug deploy run
