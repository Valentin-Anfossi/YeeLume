"""Qt application bootstrap and visual helpers."""

import colorsys
import math
import os
import signal
import sys
import time

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QGuiApplication, QColor, QPalette, QIcon, QImage
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle


def wheel_png_path():
    """Pré-rendu de la roue HSV en PNG (une seule fois, mis en cache) — évite tout
    repaint Canvas coûteux dans le thread principal."""
    cache_dir = os.path.expanduser("~/.cache/yeelume")
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, "wheel.png")
    if os.path.exists(path):
        return path
    size = 256
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    c = size / 2
    R = size / 2
    hole = R * 0.26
    for y in range(size):
        for x in range(size):
            dx, dy = x - c, y - c
            d = math.hypot(dx, dy)
            if d > R or d < hole:
                continue
            h = (math.degrees(math.atan2(dy, dx)) + 360) % 360
            r, g, b = colorsys.hsv_to_rgb(h / 360.0, min(1.0, (d - hole) / (R - hole)), 1.0)
            img.setPixelColor(x, y, QColor.fromRgb(int(r * 255), int(g * 255), int(b * 255)))
    img.save(path)
    return path


def dark_palette():
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#12141a"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#e8e8e8"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#1a1d24"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#14171e"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#e8e8e8"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#2a2e37"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#e8e8e8"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#3d7bfd"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    return pal


def run_app(backend_factory, app_dir, argv=None):
    argv = sys.argv if argv is None else argv

    # App graphique : ne jamais être stoppée par le contrôle de jobs du terminal
    # (SIGTSTP = Ctrl+Z, SIGTTIN/SIGTTOU = I/O terminal en arrière-plan).
    for sig in (signal.SIGTSTP, signal.SIGTTIN, signal.SIGTTOU):
        try:
            signal.signal(sig, signal.SIG_IGN)
        except (ValueError, OSError):
            pass

    QQuickStyle.setStyle("Fusion")
    app = QGuiApplication(argv)
    app.setApplicationName("yeelume")
    app.setOrganizationName("vanfossi")
    icon_png = os.path.join(app_dir, "assets", "icon_small.png")
    if os.path.exists(icon_png):
        app.setWindowIcon(QIcon(icon_png))
    app.setPalette(dark_palette())

    backend = backend_factory()  # aucun blocage réseau ici
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("wheelImage", "file://" + wheel_png_path())
    qml_file = os.path.join(app_dir, "qml", "main.qml")
    engine.load(QUrl.fromLocalFile(qml_file))
    if not engine.rootObjects():
        print(f"ERREUR: impossible de charger {qml_file}", file=sys.stderr)
        return 1

    # scan auto en arrière-plan peu après l'ouverture (non bloquant)
    QTimer.singleShot(800, backend.discover)

    # heartbeat de debug : YEELIGHT_HB=1 → log toutes les 2s (détecte un freeze de la boucle Qt)
    if os.environ.get("YEELIGHT_HB"):
        def hb():
            print(f"[hb {time.strftime('%H:%M:%S')}] rows={backend.model.rowCount()}", flush=True)
        timer = QTimer()
        timer.setInterval(2000)
        timer.timeout.connect(hb)
        timer.start()

    if "--smoke-test" in argv:
        def check():
            print("SMOKE: roots =", len(engine.rootObjects()),
                  "| rows =", backend.model.rowCount(), flush=True)
            for i in range(backend.model.rowCount()):
                print("SMOKE bulb", i, "=", backend.bulbInfo(i), flush=True)
            app.quit()
        QTimer.singleShot(6000, check)

    return app.exec()
