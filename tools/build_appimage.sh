#!/usr/bin/env bash
# Build a YeeLume AppImage (x86_64 Linux).
# Usage: ./tools/build_appimage.sh
# Requires: curl, python3 + PySide6 (pip), and ~30MB of tools auto-downloaded
# into tools/ (linuxdeploy + appimagetool).
#
# Note: built against the host glibc — the AppImage targets distros with a
# glibc >= the build host (for older distros, build inside a manylinux container).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLS="$ROOT/tools"
BUILD="$ROOT/build"
APPDIR="$BUILD/AppDir"
OUT="$ROOT/build/YeeLume-x86_64.AppImage"

mkdir -p "$TOOLS" "$BUILD"
cd "$TOOLS"

# --- fetch build tools if missing ---
[ -x linuxdeploy-x86_64.AppImage ] || curl -sL -o linuxdeploy-x86_64.AppImage \
    https://github.com/linuxdeploy/linuxdeploy/releases/download/continuous/linuxdeploy-x86_64.AppImage
[ -x appimagetool-x86_64.AppImage ] || curl -sL -o appimagetool-x86_64.AppImage \
    https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-x86_64.AppImage
chmod +x *.AppImage

export PATH="$TOOLS:$PATH"
# FUSE is often unavailable in containers/CI
LINUXDEPLOY_ARGS=(--appimage-extract-and-run)
APPIMAGETOOL_ARGS=(--appimage-extract-and-run)

# --- locate PySide6/shiboken6 from the python env ---
SITE="$(env -u LD_LIBRARY_PATH python3 -c 'import PySide6, os; print(os.path.dirname(os.path.dirname(PySide6.__file__)))')"
echo "==> PySide6 site-packages: $SITE"

# --- assemble AppDir ---
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/share/yeelume" "$APPDIR/usr/lib/python"

# app code
cp "$ROOT/yeelume.py" "$ROOT/yeelume_qml.py" \
   "$ROOT/provision.py" "$ROOT/miio.py" "$ROOT/miio_aes.py" \
   "$APPDIR/usr/share/yeelume/"
cp -r "$ROOT/yeelume_core" "$ROOT/yeelume_desktop" \
      "$ROOT/qml" "$ROOT/assets" "$APPDIR/usr/share/yeelume/"
find "$APPDIR/usr/share/yeelume" -type d -name __pycache__ -prune -exec rm -rf {} +

# python deps — keep only the modules the app uses (the rest have missing system libs)
cp -r "$SITE/PySide6" "$APPDIR/usr/lib/python/"
[ -d "$SITE/shiboken6" ] && cp -r "$SITE/shiboken6" "$APPDIR/usr/lib/python/"
cd "$APPDIR/usr/lib/python/PySide6"
KEEP='^(libpyside|libshiboken)|^(QtCore|QtGui|QtWidgets|QtQml|QtQuick|QtQuickControls2|QtQuickLayouts|QtNetwork|QtSvg|QtPrintSupport|QtOpenGL)\.'
for so in *.so; do [[ "$so" =~ $KEEP ]] || rm -f "$so"; done
rm -rf Qt 2>/dev/null
cd "$ROOT"

# Qt6 (system package layout: libs in /usr/lib, plugins/qml in /usr/lib/qt6)
cp -a /usr/lib/libQt6*.so* "$APPDIR/usr/lib/" 2>/dev/null || true
mkdir -p "$APPDIR/usr/lib/qt6/plugins" "$APPDIR/usr/lib/qt6/qml"
for d in platforms styles platforminputcontexts egldeviceintegrations xcbglintegrations wayland-decoration-client wayland-graphics-integration-client; do
    [ -d "/usr/lib/qt6/plugins/$d" ] && cp -r "/usr/lib/qt6/plugins/$d" "$APPDIR/usr/lib/qt6/plugins/"
done
# image formats / icon engines: Qt builtins only (kimg_* / kicon_* have missing deps)
for d in imageformats iconengines; do
    if [ -d "/usr/lib/qt6/plugins/$d" ]; then
        mkdir -p "$APPDIR/usr/lib/qt6/plugins/$d"
        find "/usr/lib/qt6/plugins/$d" -maxdepth 1 -name "q*.so" -exec cp {} "$APPDIR/usr/lib/qt6/plugins/$d/" \;
    fi
done
for d in Qt QtQml QtQuick QtGraphicalEffects; do
    [ -d "/usr/lib/qt6/qml/$d" ] && cp -r "/usr/lib/qt6/qml/$d" "$APPDIR/usr/lib/qt6/qml/"
done

# launcher
cat > "$APPDIR/usr/bin/yeelume" <<EOF
#!/bin/sh
exec python3 "$APPDIR/usr/share/yeelume/yeelume_qml.py" "\$@"
EOF
chmod +x "$APPDIR/usr/bin/yeelume"

# AppRun
cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "${APPIMAGE:-$0}")")"
export PYTHONPATH="$HERE/usr/lib/python${PYTHONPATH:+:$PYTHONPATH}"
export LD_LIBRARY_PATH="$HERE/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export QT_PLUGIN_PATH="$HERE/usr/lib/qt6/plugins"
export QML2_IMPORT_PATH="$HERE/usr/lib/qt6/qml"
exec python3 "$HERE/usr/share/yeelume/yeelume_qml.py" "$@"
EOF
chmod +x "$APPDIR/AppRun"

# desktop entry + icon at AppDir root (picked up by appimagetool)
cat > "$APPDIR/yeelume.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=YeeLume
Comment=Control your Yeelight lamps
Exec=yeelume
Icon=yeelume
Terminal=false
Categories=Utility;Qt;
EOF
cp "$ROOT/assets/icon_small.png" "$APPDIR/yeelume.png"

# --- let linuxdeploy collect shared-lib deps of python3 + all Qt/PySide .so ---
# the AppImage runtime scrubs LD_LIBRARY_PATH, so Qt libs must live in usr/lib (done above)
mapfile -t SOS < <(find "$APPDIR/usr/lib/python" "$APPDIR/usr/lib/qt6/plugins" -name '*.so*' -type f 2>/dev/null)
ARGS=()
for so in "${SOS[@]}"; do ARGS+=(--executable "$so"); done
echo "==> linuxdeploy with ${#SOS[@]} libraries..."
export LD_LIBRARY_PATH="$APPDIR/usr/lib/python/PySide6/Qt/lib:$SITE/PySide6/Qt/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
"$TOOLS/linuxdeploy-x86_64.AppImage" "${LINUXDEPLOY_ARGS[@]}" --appdir "$APPDIR" \
    --executable /usr/bin/python3 "${ARGS[@]}" \
    --desktop-file "$APPDIR/yeelume.desktop" \
    --icon-file "$APPDIR/yeelume.png" \
    --output appimage

# linuxdeploy may drop the AppImage in cwd/$HOME depending on runtime; normalize name
FOUND="$(find "$ROOT" "$TOOLS" "$HOME" -maxdepth 1 -name 'YeeLume*.AppImage' -mmin -10 2>/dev/null | head -1)"
[ -n "$FOUND" ] && mv "$FOUND" "$OUT"
chmod +x "$OUT"
echo "==> Built: $OUT ($(du -h "$OUT" | cut -f1))"
