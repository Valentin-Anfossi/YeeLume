# Installation and packaging

[← Documentation index](../README.md#documentation)

## Source installation

`install.sh` integrates a checkout with a Linux desktop:

- detects an existing PySide6 installation or installs dependencies through the available package manager/pip;
- installs `assets/icon_small.png` in the hicolor icon theme;
- creates the `yeelume` CLI symlink in `~/.local/bin`;
- writes the desktop entry in `~/.local/share/applications`;
- optionally enables autostart with `./install.sh --autostart`.

The launcher points at the checkout, so the Python packages and QML components must remain together. `./install.sh --uninstall` removes the integration files but keeps the user config.

## AppImage

Build with:

```bash
./tools/build_appimage.sh
```

The script requires `curl`, Python 3 and PySide6. It downloads `linuxdeploy` and `appimagetool` into `tools/` when missing, then creates:

```text
build/YeeLume-x86_64.AppImage
```

The AppDir contains the root Python files, `yeelume_core/`, `yeelume_desktop/`, `qml/` and `assets/`; packaged `__pycache__` directories are removed. PySide6, Qt libraries and the required QML modules are bundled. The build targets a glibc version at least as recent as the build host.

The small assets are intentional: `assets/icon_small.png` is used for the application/desktop icon and `AppTitle.qml` uses the small icon and light-text variants for the UI title.

## Smoke testing a package layout

Copy the same application files into a temporary AppDir-like directory, set `PYTHONPATH` to it, and run:

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=/path/to/AppDir/usr/share/yeelume \
  python3 /path/to/AppDir/usr/share/yeelume/yeelume_qml.py --smoke-test
```

This checks imports and QML loading without producing a full AppImage. See [testing](testing.md) for the complete harness suite and [credits](credits.md) for packaging references.
