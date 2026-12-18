#!/usr/bin/env python3
"""
yeelight_tray.py — icône dans la barre des tâches KDE (PyQt6) pour contrôler
les lampes Yeelight du réseau local.

  - clic gauche sur l'icône : panneau de contrôle (on/off, luminosité, couleur, température)
  - clic droit : menu (ouvrir, rechercher, tout allumer/éteindre, quitter)
  - l'icône prend la couleur actuelle de la lampe
  - scan auto au démarrage + rescan périodique, config dans ~/.config/yeelight-kde/config.json

Lancement :  python3 yeelight_tray.py        (--smoke-test pour un test sans écran)
"""
import json
import os
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PyQt6.QtWidgets import (QApplication, QSystemTrayIcon, QMenu, QWidget, QVBoxLayout,
                             QHBoxLayout, QLabel, QPushButton, QSlider, QGroupBox,
                             QScrollArea, QColorDialog)
from PyQt6.QtCore import Qt, QTimer, QObject, pyqtSignal, QLockFile, QEvent
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtGui import (QIcon, QPixmap, QColor, QPainter, QAction, QCursor,
                         QRadialGradient)

from yeelight import Bulb, BulbError, discover, load_config, save_config, PROPS_STATE

APP_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_PNG = os.path.expanduser("~/.local/share/icons/yeelight-kde.png")


def hex_of(v):
    try:
        return f"#{int(v):06X}"
    except (TypeError, ValueError):
        return "#000000"


def make_pixmap(color, size=64):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QRadialGradient(size / 2, size * 0.42, 2, size / 2, size / 2, size * 0.5)
    g.setColorAt(0, QColor(color).lighter(170))
    g.setColorAt(1, QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawEllipse(3, 3, size - 6, size - 6)
    p.end()
    return pm


class Bridge(QObject):
    """Signaux émis depuis les threads des lampes → thread Qt (connexion auto-queued)."""
    props_changed = pyqtSignal(object, dict)   # (bulb, params)
    scan_done = pyqtSignal(list)                # [Bulb]


class BulbCard(QGroupBox):
    def __init__(self, bulb, pool, parent=None):
        super().__init__(parent)
        self.bulb = bulb
        self.pool = pool
        self.setTitle(f"{bulb.name}  ({bulb.host})")
        lay = QVBoxLayout(self)

        row = QHBoxLayout()
        self.power_btn = QPushButton("OFF")
        self.power_btn.setCheckable(True)
        self.power_btn.setFixedWidth(52)
        self.power_btn.clicked.connect(self.on_power)
        self.state_lbl = QLabel("…")
        row.addWidget(self.power_btn)
        row.addWidget(self.state_lbl, 1)
        lay.addLayout(row)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Lumière"))
        self.bright = QSlider(Qt.Orientation.Horizontal)
        self.bright.setRange(1, 100)
        self.bright.sliderReleased.connect(self.on_bright)
        self.bright_val = QLabel("100")
        self.bright.valueChanged.connect(lambda v: self.bright_val.setText(str(v)))
        row2.addWidget(self.bright, 1)
        row2.addWidget(self.bright_val)
        lay.addLayout(row2)

        row3 = QHBoxLayout()
        self.color_btn = QPushButton("Couleur…")
        self.color_btn.clicked.connect(self.on_color)
        self.swatch = QLabel("  ")
        self.swatch.setFixedSize(18, 18)
        self.swatch.setStyleSheet("background:#000;border-radius:4px;")
        row3.addWidget(self.color_btn)
        row3.addWidget(self.swatch)
        row3.addStretch(1)
        lay.addLayout(row3)

        row4 = QHBoxLayout()
        row4.addWidget(QLabel("Température"))
        self.ct = QSlider(Qt.Orientation.Horizontal)
        self.ct.setRange(1700, 6500)
        self.ct.sliderReleased.connect(self.on_ct)
        self.ct_val = QLabel("4000K")
        self.ct.valueChanged.connect(lambda v: self.ct_val.setText(f"{v}K"))
        row4.addWidget(self.ct, 1)
        row4.addWidget(self.ct_val)
        lay.addLayout(row4)

        self.refresh_ui()

    def on_power(self):
        on = self.power_btn.isChecked()
        self.pool.submit(self._safe, lambda: self.bulb.power(on, "smooth", 400))

    def on_bright(self):
        v = self.bright.value()
        self.pool.submit(self._safe, lambda: self.bulb.bright(v, "smooth", 400))

    def on_ct(self):
        k = self.ct.value()
        self.pool.submit(self._safe, lambda: self.bulb.ct(k, "smooth", 400))

    def on_color(self):
        cur = QColor.fromRgb(int(self.bulb.props.get("rgb") or 0xFFFFFF))
        col = QColorDialog.getColor(cur, self, f"Couleur — {self.bulb.name}")
        if col.isValid():
            self.pool.submit(self._safe, lambda: self.bulb.rgb(col.red(), col.green(), col.blue(), "smooth", 400))

    def _safe(self, fn):
        try:
            fn()
        except BulbError as e:
            print(f"[tray] {e}", file=sys.stderr)

    def refresh_ui(self):
        p = self.bulb.props
        on = p.get("power") == "on"
        self.power_btn.blockSignals(True)
        self.power_btn.setChecked(on)
        self.power_btn.setText("ON" if on else "OFF")
        self.power_btn.blockSignals(False)
        b = p.get("bright")
        if b not in (None, ""):
            self.bright.blockSignals(True)
            self.bright.setValue(int(b))
            self.bright.blockSignals(False)
        ct = p.get("ct")
        if ct not in (None, ""):
            self.ct.blockSignals(True)
            self.ct.setValue(int(ct))
            self.ct.blockSignals(False)
        rgb = p.get("rgb")
        if rgb not in (None, ""):
            self.swatch.setStyleSheet(f"background:{hex_of(rgb)};border-radius:4px;")
            self.state_lbl.setText(f"mode {p.get('color_mode', '?')} · {hex_of(rgb)}")
        else:
            self.state_lbl.setText(f"mode {p.get('color_mode', '?')}")


class Panel(QWidget):
    def __init__(self, app):
        # Sous Wayland, un Qt.Popup "grab" exige un transientParent ayant reçu de
        # l'input (xdg_popup) -> Qt plante avec "Failed to create grabbing popup".
        # On utilise donc une fenêtre Tool frameless, fermée manuellement quand
        # elle perd le focus (équivalent du comportement popup).
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.app = app
        self.cards = {}
        root = QVBoxLayout(self)
        head = QHBoxLayout()
        head.addWidget(QLabel("<b>💡 Yeelight</b>"))
        head.addStretch(1)
        self.scan_btn = QPushButton("🔍 Rechercher")
        self.scan_btn.clicked.connect(app.start_scan)
        head.addWidget(self.scan_btn)
        root.addLayout(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.cards_box = QWidget()
        self.cards_lay = QVBoxLayout(self.cards_box)
        self.cards_lay.setContentsMargins(2, 2, 2, 2)
        self.scroll.setWidget(self.cards_box)
        root.addWidget(self.scroll)

        glob = QHBoxLayout()
        b_on = QPushButton("Tout allumer")
        b_off = QPushButton("Tout éteindre")
        b_on.clicked.connect(lambda: app.for_all(lambda b: b.power(True, "smooth", 400)))
        b_off.clicked.connect(lambda: app.for_all(lambda b: b.power(False, "smooth", 400)))
        glob.addWidget(b_on)
        glob.addWidget(b_off)
        root.addLayout(glob)
        self.setMinimumWidth(340)

    def set_bulbs(self, bulbs):
        while self.cards_lay.count():
            item = self.cards_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self.cards = {}
        for b in bulbs:
            card = BulbCard(b, self.app.pool, self.cards_box)
            self.cards[b.host] = card
            self.cards_lay.addWidget(card)
        self.cards_lay.addStretch(1)
        n = max(1, len(bulbs))
        self.scroll.setMinimumHeight(min(430, 150 * n + 10))
        self.scroll.setMaximumHeight(min(430, 150 * n + 10))
        self.adjustSize()

    def event(self, ev):
        if ev.type() == QEvent.Type.WindowDeactivate:
            # fermeture "clic à l'extérieur" ; on ignore la désactivation si une
            # boîte de dialogue modale est ouverte (ex : QColorDialog)
            if QApplication.activeModalWidget() is None:
                self.hide()
        return super().event(ev)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(ev)


class TrayApp(QObject):
    def __init__(self, qtapp):
        super().__init__()
        self.qtapp = qtapp
        self.cfg = load_config()
        self.pool = ThreadPoolExecutor(max_workers=8)
        self.bridge = Bridge()
        self.bridge.props_changed.connect(self.on_props)
        self.bridge.scan_done.connect(self.on_scan_done)
        self.bulbs = []

        self.panel = Panel(self)
        self.tray = QSystemTrayIcon(self)
        self.tray.setToolTip("Yeelight — clic pour le panneau")
        self.tray.setIcon(QIcon(make_pixmap(QColor("#888888"))))

        self.menu = QMenu()
        for text, fn in [
            ("Ouvrir le panneau", self.toggle_panel),
            ("🔍 Rechercher les lampes", self.start_scan),
            ("Tout allumer", lambda: self.for_all(lambda b: b.power(True, "smooth", 400))),
            ("Tout éteindre", lambda: self.for_all(lambda b: b.power(False, "smooth", 400))),
            ("Quitter", self.quit),
        ]:
            a = QAction(text, self.menu)
            a.triggered.connect(fn)
            self.menu.addAction(a)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.on_activated)
        self.tray.show()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_all)
        self.timer.start(4000)

        self.start_scan()

    # ---------- scan / découverte ----------

    def start_scan(self):
        def work():
            cfg = load_config()
            subs = cfg.get("subnets", "auto")
            found = discover(subs)
            known = {b["ip"]: b for b in cfg.get("bulbs", [])}
            merged = []
            for b in found:
                name = (known.get(b.host, {}).get("name")) or b.props.get("name") or b.host
                merged.append({"ip": b.host, "name": name})
            for ip, spec in known.items():
                if ip not in {m["ip"] for m in merged}:
                    merged.append(spec)
            cfg["bulbs"] = merged
            save_config(cfg)
            self.bridge.scan_done.emit(found)
            for b in found:
                b.close()
        threading.Thread(target=work, daemon=True).start()

    def on_scan_done(self, _found):
        cfg = load_config()
        old = {b.host: b for b in self.bulbs}
        self.bulbs = []
        for spec in cfg.get("bulbs", []):
            b = old.get(spec["ip"])
            if b is None:
                try:
                    b = Bulb(spec["ip"], name=spec.get("name") or spec["ip"])
                    b.add_listener(self._on_bulb_props)
                except Exception:
                    continue
            else:
                b.name = spec.get("name") or b.name
            self.bulbs.append(b)
        self.panel.set_bulbs(self.bulbs)
        self.refresh_all()
        self.refresh_icon()

    def _on_bulb_props(self, bulb, params):
        self.bridge.props_changed.emit(bulb, params)

    # ---------- actions ----------

    def for_all(self, fn):
        for b in self.bulbs:
            self.pool.submit(self._safe, b, fn)

    def _safe(self, b, fn):
        try:
            fn(b)
        except BulbError as e:
            print(f"[tray] {e}", file=sys.stderr)

    def refresh_all(self):
        for b in self.bulbs:
            def w(b=b):
                try:
                    p = b.get_props(PROPS_STATE)
                    self.bridge.props_changed.emit(b, p)
                except BulbError as e:
                    print(f"[tray] {e}", file=sys.stderr)
            self.pool.submit(w)

    # ---------- UI ----------

    def on_props(self, bulb, params):
        card = self.panel.cards.get(bulb.host)
        if card is not None:
            card.refresh_ui()
        self.refresh_icon()

    def refresh_icon(self):
        color = QColor("#777777")
        for b in self.bulbs:
            if b.props.get("power") == "on":
                rgb = b.props.get("rgb")
                color = QColor.fromRgb(int(rgb)) if rgb not in (None, "") else QColor("#FFD580")
                break
        self.tray.setIcon(QIcon(make_pixmap(color)))

    def on_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_panel()

    def toggle_panel(self):
        if self.panel.isVisible():
            self.panel.hide()
            return
        self.refresh_all()
        self.panel.adjustSize()
        pos = QCursor.pos()
        x = max(0, pos.x() - self.panel.width() // 2)
        y = pos.y() - self.panel.height() - 14
        if y < 0:
            y = pos.y() + 24
        self.panel.move(x, y)
        self.panel.show()
        self.panel.raise_()
        self.panel.activateWindow()

    def quit(self):
        for b in self.bulbs:
            try:
                b.close()
            except Exception:
                pass
        self.qtapp.quit()


LOCK_PATH = "/tmp/yeelight-tray.lock"
IPC_NAME = f"yeelight-tray-{os.getuid()}"


def lock_holder():
    """Retourne (pid, état) du processus qui détient le lock, (None, None) si périmé."""
    try:
        with open(LOCK_PATH, encoding="utf-8") as f:
            pid = int(f.read().split()[0])
    except Exception:
        return None, None
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            cmd = f.read().replace(b"\0", b" ").decode(errors="replace")
        with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
            state = f.read().rsplit(")", 1)[1].split()[0]
    except OSError:
        return None, None
    if "yeelight_tray" not in cmd:
        return None, None  # PID recyclé par un autre processus → lock périmé
    return pid, state


def terminate_stopped_instance(pid):
    """Instance arrêtée (Ctrl+Z, état T) : on la réveille et on la quitte proprement."""
    print(f"Instance arrêtée détectée (PID {pid}), je la termine proprement…", flush=True)
    try:
        os.kill(pid, signal.SIGCONT)
        os.kill(pid, signal.SIGTERM)
        for _ in range(30):
            if not os.path.exists(f"/proc/{pid}"):
                break
            time.sleep(0.1)
        if os.path.exists(f"/proc/{pid}"):
            os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def ping_running_instance():
    """Demande à l'instance active d'ouvrir son panneau. True si elle a répondu."""
    sock = QLocalSocket()
    sock.connectToServer(IPC_NAME)
    if not sock.waitForConnected(1000):
        return False
    sock.write(b"show")
    ok = sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return ok


def start_ipc_server(tray):
    server = QLocalServer()
    QLocalServer.removeServer(IPC_NAME)
    if not server.listen(IPC_NAME):
        return None
    def on_conn():
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            def handle(c=conn):
                try:
                    if c.waitForReadyRead(500):
                        if bytes(c.readAll()).strip() == b"show":
                            tray.toggle_panel()
                finally:
                    c.deleteLater()
            QTimer.singleShot(0, handle)
    server.newConnection.connect(on_conn)
    return server


def main():
    smoke = "--smoke-test" in sys.argv
    app = QApplication(sys.argv)
    app.setApplicationName("yeelight-tray")
    app.setQuitOnLastWindowClosed(False)

    # SIGTERM/SIGINT → quit() propre (libère le lock, ferme les sockets des lampes)
    def _sig(_signum, _frame):
        app.quit()
    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)

    lock = None
    if not smoke:
        lock = QLockFile(LOCK_PATH)
        if not lock.tryLock(100):
            pid, state = lock_holder()
            if pid is not None and state not in ("T", "t"):
                # instance saine déjà en cours → on lui demande d'ouvrir le panneau
                if ping_running_instance():
                    print("Une instance est déjà active — panneau rouvert.")
                    return 0
                print("Une instance tourne déjà mais ne répond pas.", file=sys.stderr)
                return 1
            if pid is not None:
                terminate_stopped_instance(pid)
            try:
                os.unlink(LOCK_PATH)
            except OSError:
                pass
            lock = QLockFile(LOCK_PATH)
            if not lock.tryLock(100):
                print(f"Impossible de verrouiller {LOCK_PATH}", file=sys.stderr)
                return 1

    tray = TrayApp(app)
    ipc = None if smoke else start_ipc_server(tray)

    if not QSystemTrayIcon.isSystemTrayAvailable():
        print("TRAY_UNAVAILABLE (normal sans session graphique / offscreen)")

    if smoke:
        def smoke_scan():
            print("SMOKE: scan du réseau…", flush=True)
            def work():
                found = discover()
                out = []
                for b in found:
                    try:
                        out.append({"ip": b.host, "props": b.get_props()})
                    except Exception as e:
                        out.append({"ip": b.host, "error": str(e)})
                    b.close()
                print("SMOKE_RESULT " + json.dumps(out, ensure_ascii=False), flush=True)
            threading.Thread(target=work, daemon=True).start()
        def smoke_ui():
            tray.toggle_panel()   # exerce l'ouverture du panneau
            tray.refresh_all()
            print("SMOKE_UI: panneau ouvert, cartes =", len(tray.panel.cards), flush=True)
            QTimer.singleShot(1200, app.quit)
        QTimer.singleShot(500, smoke_scan)
        QTimer.singleShot(5000, smoke_ui)

    rc = app.exec()
    if lock is not None:
        lock.unlock()
    return rc


if __name__ == "__main__":
    sys.exit(main())
