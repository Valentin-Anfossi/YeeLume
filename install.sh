#!/usr/bin/env bash
# YeeLume installer — Linux (XDG desktop integration)
# Usage: ./install.sh [--uninstall] [--autostart]
# Works on any freedesktop-compliant desktop (KDE, GNOME, XFCE, ...).
# Detects pacman / apt / dnf / zypper, falls back to pip for PySide6.
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_NAME="YeeLume"
DESKTOP_ID="yeelume"

BIN_DIR="$HOME/.local/bin"
APPS_DIR="$HOME/.local/share/applications"
ICONS_DIR="$HOME/.local/share/icons"
AUTOSTART_DIR="$HOME/.config/autostart"

log()  { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31mxx\033[0m %s\n' "$*" >&2; exit 1; }

need_pyside6() {
    python3 -c 'import PySide6' 2>/dev/null && return 0
    env -u LD_LIBRARY_PATH python3 -c 'import PySide6' 2>/dev/null && return 0
    return 1
}

install_deps() {
    if need_pyside6; then log "PySide6 already installed"; return; fi
    log "Installing Python 3 + PySide6..."
    local pm=""
    if command -v pacman >/dev/null; then pm=pacman
    elif command -v apt-get >/dev/null; then pm=apt
    elif command -v dnf >/dev/null; then pm=dnf
    elif command -v zypper >/dev/null; then pm=zypper
    fi
    case "$pm" in
        pacman) sudo pacman -S --needed --noconfirm python pyside6 ;;
        apt)    sudo apt-get update -qq && sudo apt-get install -y python3 python3-pip \
                    && sudo apt-get install -y python3-pyside6 2>/dev/null || true ;;
        dnf)    sudo dnf install -y python3 python3-pyside6 ;;
        zypper) sudo zypper install -y python3 python3-PySide6 ;;
        *)      warn "No supported package manager found" ;;
    esac
    if ! need_pyside6; then
        log "Falling back to pip..."
        python3 -m pip install --user PySide6 || die "Could not install PySide6 (pip failed)"
    fi
    need_pyside6 || die "PySide6 still missing after install"
    log "PySide6 OK"
}

install_files() {
    log "Installing $APP_NAME from $SRC_DIR"
    mkdir -p "$BIN_DIR" "$APPS_DIR" "$ICONS_DIR" "$AUTOSTART_DIR"

    # icon (hicolor theme so Icon=yeelume resolves)
    mkdir -p "$ICONS_DIR/hicolor/256x256/apps"
    cp "$SRC_DIR/assets/icon_small.png" "$ICONS_DIR/hicolor/256x256/apps/yeelume.png"
    # Remove the legacy location to avoid keeping a stale icon after upgrades.
    rm -f "$ICONS_DIR/hicolor/128x128/apps/yeelume.png"

    # CLI symlink
    ln -sfn "$SRC_DIR/yeelume" "$BIN_DIR/yeelume"

    # desktop entry (XDG) — shows up in the app menu of any Linux DE
    cat > "$APPS_DIR/$DESKTOP_ID.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=$APP_NAME
Comment=Control your Yeelight lamps
Exec=/usr/bin/env python3 $SRC_DIR/yeelume_qml.py
Icon=yeelume
Terminal=false
Categories=Utility;Qt;
EOF
    chmod +x "$SRC_DIR/yeelume_qml.py" "$SRC_DIR/yeelume"

    # optional autostart at login
    if [[ "${1:-}" == "--autostart" ]]; then
        cp "$APPS_DIR/$DESKTOP_ID.desktop" "$AUTOSTART_DIR/$DESKTOP_ID.desktop"
        log "Autostart enabled ($AUTOSTART_DIR)"
    fi

    command -v update-desktop-database >/dev/null && update-desktop-database "$APPS_DIR" 2>/dev/null || true
    command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -f -t "$ICONS_DIR" 2>/dev/null || true

    log "Done. '$APP_NAME' should appear in your application menu."
    log "Run it now:  python3 $SRC_DIR/yeelume_qml.py   (or CLI: yeelume discover)"
}

uninstall_files() {
    log "Uninstalling $APP_NAME"
    rm -f "$APPS_DIR/$DESKTOP_ID.desktop" "$AUTOSTART_DIR/$DESKTOP_ID.desktop" \
          "$BIN_DIR/yeelume" "$ICONS_DIR/hicolor/256x256/apps/yeelume.png" \
          "$ICONS_DIR/hicolor/128x128/apps/yeelume.png"
    command -v update-desktop-database >/dev/null && update-desktop-database "$APPS_DIR" 2>/dev/null || true
    log "Removed desktop entry, icon and CLI symlink. Config kept in ~/.config/yeelume/"
}

case "${1:-}" in
    --uninstall) uninstall_files ;;
    --autostart|"") install_deps; install_files "$@" ;;
    *) die "Unknown option: $1 (use --uninstall or --autostart)" ;;
esac
