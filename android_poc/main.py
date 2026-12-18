"""YeeLume Android — UI Kivy (packagée en APK avec buildozer, voir buildozer.spec).

Design porté de l'app desktop : thème sombre theme.kv (palette #0e1116/#1a1d24/#FFE135),
cartes arrondies, pastille or avec halo, roue de couleur HSV (wheel.py), slider CT en
dégradé kelvin.

Test desktop :  python3 main.py
Build APK   :  ./build.sh android debug deploy run   (voir README.md)
Logique dans controller.py (pur Python, réutilise yeelume.py tel quel).
"""
import colorsys
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kivy.app import App
from kivy.clock import Clock
from kivy.core.image import Image as CoreImage
from kivy.graphics import Color, Ellipse, Rectangle, RoundedRectangle
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.screenmanager import Screen, ScreenManager
from kivy.uix.slider import Slider
from kivy.uix.spinner import Spinner
from kivy.uix.switch import Switch
from kivy.uix.widget import Widget
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

import yeelume
from controller import BulbController
from wheel import wheel_png
from yeelume import load_config, save_config

Builder.load_file(os.path.join(os.path.dirname(os.path.abspath(__file__)), "theme.kv"))

# ---------- traductions ----------
TR = {
    "en": {
        "title": "💡 YeeLume", "refresh": "🔄", "all_on": "All ON", "all_off": "All OFF",
        "lamps": "lamp(s)", "no_bulbs": "No bulbs yet — scan or add one",
        "on": "on", "off": "off", "offline": "offline",
        "add_lamp": "＋ Add lamp", "settings": "⚙ Settings",
        "tab_rooms": "Rooms", "tab_lights": "Lights", "rooms": "room(s)", "no_rooms": "No rooms yet",
        "back": "← Back", "brightness": "Brightness", "color": "Color",
        "ct": "White temp", "name": "Name", "save": "Save",
        "language": "Language", "scan_lan": "🔄 Scan LAN",
        "add_hint": "Scan finds Yeelights already on this WiFi.\n"
                    "To onboard a brand-new bulb (softAP provisioning), first connect this phone "
                    "manually to the bulb's WiFi (yeelink-*), then come back and scan.",
        "power": "Power", "host": "Address", "model": "Model",
    },
    "fr": {
        "title": "💡 YeeLume", "refresh": "🔄", "all_on": "Tout ON", "all_off": "Tout OFF",
        "lamps": "lampe(s)", "no_bulbs": "Aucune lampe — scanne ou ajoute-en une",
        "on": "allumée", "off": "éteinte", "offline": "hors ligne",
        "add_lamp": "＋ Ajouter", "settings": "⚙ Réglages",
        "tab_rooms": "Pièces", "tab_lights": "Lampes", "rooms": "pièce(s)", "no_rooms": "Aucune pièce",
        "back": "← Retour", "brightness": "Luminosité", "color": "Couleur",
        "ct": "Température", "name": "Nom", "save": "OK",
        "language": "Langue", "scan_lan": "🔄 Scanner le réseau",
        "add_hint": "Le scan trouve les Yeelight déjà sur ce WiFi.\n"
                    "Pour une ampoule neuve (provisioning softAP), connecte d'abord ce téléphone "
                    "au WiFi de l'ampoule (yeelink-*), puis reviens et scanne.",
        "power": "Alimentation", "host": "Adresse", "model": "Modèle",
    },
}


# palette desktop (qml/main.qml)
C_BG = (0.055, 0.066, 0.086, 1)        # #0e1116
C_HEADER = (0.102, 0.114, 0.141, 1)    # #1a1d24
C_CARD_A = (0.102, 0.114, 0.141, 1)    # #1a1d24
C_CARD_B = (0.090, 0.102, 0.129, 1)    # #171a21
C_CARD_SEL = (0.169, 0.227, 0.333, 1)  # #2b3a55
C_BTN = (0.137, 0.157, 0.196, 1)     # #232833
C_BTN_DOWN = (0.23, 0.27, 0.35, 1)
C_TEXT = (0.933, 0.933, 0.933, 1)      # #eeeeee
C_SUB = (0.561, 0.639, 0.749, 1)       # #8fa3bf
C_GOLD = (1.0, 0.882, 0.208, 1)         # #FFE135
C_GOLD_BORDER = (1.0, 0.969, 0.682, 1) # #FFF7AE
C_OFF = (0.29, 0.31, 0.35, 1)         # #4a4f5a


def tr(lang, key):
    return TR.get(lang, TR["en"]).get(key, key)


def hex_rgba(hx, a=1.0):
    v = int(hx.lstrip("#"), 16)
    return ((v >> 16) / 255.0, ((v >> 8) & 0xFF) / 255.0, (v & 0xFF) / 255.0, a)


# ---------- widgets custom ----------

class DotButton(Widget):
    """Pastille cliquable : halo or concentrique + cœur or (comme la desktop).
    size_hint_y=1 -> occupe toute la hauteur de la carte et se centre verticalement."""
    def __init__(self, on, **kw):
        super().__init__(size_hint=(None, 1), width=dp(48), **kw)
        self.on = on
        with self.canvas:
            if on:
                Color(1.0, 0.843, 0.0, 0.12)
                self._g3 = Ellipse(pos=self.pos, size=self.size)
                Color(1.0, 0.843, 0.0, 0.20)
                self._g2 = Ellipse(pos=self.pos, size=self.size)
                Color(1.0, 0.843, 0.0, 0.33)
                self._g1 = Ellipse(pos=self.pos, size=self.size)
            if on:
                Color(*C_GOLD)
            else:
                Color(*C_OFF)
            self._dot = Ellipse(pos=self.pos, size=(dp(16), dp(16)))
            if on:
                Color(*C_GOLD_BORDER)
            else:
                Color(0, 0, 0, 0.4)
            self._ring = Ellipse(pos=self.pos, size=(dp(16), dp(16)))
        # anneau fin autour du cœur
        self.on_release_cb = None
        self.bind(pos=self._upd, size=self._upd)
        self._upd()

    def _upd(self, *a):
        cx, cy = self.x + self.width / 2, self.y + self.height / 2
        for g in (getattr(self, "_g3", None), getattr(self, "_g2", None), getattr(self, "_g1", None)):
            if g is not None:
                g.pos = (cx - self.width / 2, cy - self.height / 2)
                g.size = (self.width, self.height)
        d = dp(16)
        self._dot.pos = (cx - d / 2, cy - d / 2)
        self._dot.size = (d, d)
        self._ring.pos = (cx - d / 2 - dp(1), cy - d / 2 - dp(1))
        self._ring.size = (d + dp(2), d + dp(2))

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            if self.on_release_cb:
                self.on_release_cb()
            return True
        return super().on_touch_down(touch)


class BulbCard(BoxLayout):
    """Ligne liste : pastille (toggle) + corps (ouvre la lightcard), fond carte arrondie."""
    def __init__(self, app, card, index=0, **kw):
        super().__init__(size_hint_y=None, height=dp(72), spacing=dp(6),
                         padding=(dp(10), dp(6)), **kw)
        self.app = app
        self.host = card["host"]
        with self.canvas.before:
            Color(*(C_CARD_A if index % 2 else C_CARD_B))
            self._bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(10)])
        self.bind(pos=self._upd, size=self._upd)
        dot = DotButton(on=card["power"] and card["online"])
        dot.on_release_cb = lambda: app.ctrl.toggle_power(self.host)
        self.add_widget(dot)
        sub = f"{card['host']} · " + (tr(app.lang, "offline") if not card["online"] else
              (tr(app.lang, "on") + f" · {card['bright']}%" if card["power"] else tr(app.lang, "off")))
        from kivy.factory import Factory
        body = Factory.CardButton(text=f"{card['name']}\n{sub}", halign="left", valign="middle")
        body.text_size = (None, None)
        body.bind(on_release=lambda *a: app.open_detail(self.host))
        self.add_widget(body)

    def _upd(self, *a):
        self._bg.pos = self.pos
        self._bg.size = self.size


class ColorWheel(Widget):
    """Roue HSV (image pré-rendue wheel.py) + pastille centrale = couleur courante."""
    def __init__(self, png_path, **kw):
        super().__init__(**kw)
        tex = CoreImage(png_path).texture
        with self.canvas:
            self._bg = Rectangle(texture=tex, pos=self.pos, size=self.size)
        with self.canvas.after:
            self._ccolor = Color(1, 1, 1, 1)
            self._center = Ellipse(pos=self.pos, size=self.size)
            Color(0, 0, 0, 0.53)
            self._ring = Ellipse(pos=self.pos, size=self.size)
        self.bind(pos=self._upd, size=self._upd)
        self.on_pick = None
        self._tid = None
        self._ev = None
        self._last_pick = 0.0
        self._upd()

    def _upd(self, *a):
        self._bg.pos, self._bg.size = self.pos, self.size
        d = min(self.width, self.height) * 0.52
        cx, cy = self.x + self.width / 2, self.y + self.height / 2
        self._center.pos = (cx - d / 2, cy - d / 2)
        self._center.size = (d, d)
        self._ring.pos = (cx - d / 2 - dp(1), cy - d / 2 - dp(1))
        self._ring.size = (d + dp(2), d + dp(2))

    def set_center(self, hx):
        r, g, b, _ = hex_rgba(hx)
        self._ccolor.rgba = (r, g, b, 1)

    def _pick(self, x, y):
        cx, cy = self.x + self.width / 2, self.y + self.height / 2
        dx, dy = x - cx, y - cy
        d = math.hypot(dx, dy)
        R = min(self.width, self.height) / 2
        hole = R * 0.26
        if hole < d <= R:
            # Kivy: Y vers le haut ; l'image de la roue est rendue Y vers le bas
            # -> on inverse dy pour que la teinte corresponde au visuel
            h = (math.degrees(math.atan2(-dy, dx)) + 360) % 360
            s = min(1.0, (d - hole) / (R - hole))
            r, g, b = colorsys.hsv_to_rgb(h / 360.0, s, 1.0)
            hx = "#%02X%02X%02X" % (int(r * 255), int(g * 255), int(b * 255))
            self.set_center(hx)
            self._last_pick = time.time()
            if self._ev:
                self._ev.cancel()
            self._ev = Clock.schedule_once(lambda *a: self.on_pick and self.on_pick(hx), 0.25)

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            self._tid = touch.uid
            self._pick(touch.x, touch.y)
            return True
        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        if touch.uid == self._tid:
            self._pick(touch.x, touch.y)
            return True
        return super().on_touch_move(touch)

    def on_touch_up(self, touch):
        if touch.uid == self._tid:
            self._tid = None
            return True
        return super().on_touch_up(touch)


class CTSlider(Slider):
    """Slider de température avec piste en dégradé kelvin (1700K..6500K)."""
    def __init__(self, **kw):
        super().__init__(min=1700, max=6500, step=50, background_color=(0, 0, 0, 0),
                         cursor_size=(dp(22), dp(22)), background_width=dp(8), **kw)
        self.bind(pos=self._redraw, size=self._redraw)
        Clock.schedule_once(lambda *a: self._redraw(), 0)

    def _redraw(self, *a):
        self.canvas.before.clear()
        w = self.width
        if w <= 0:
            return
        n = max(2, int(w / dp(6)))
        y = self.y + self.height / 2 - dp(4)
        with self.canvas.before:
            for i in range(n):
                k = self.min + (self.max - self.min) * i / (n - 1)
                r, g, b = yeelume.kelvin_to_rgb(int(k))
                Color(r / 255.0, g / 255.0, b / 255.0, 1)
                Rectangle(pos=(self.x + w * i / n, y), size=(w / n + 1, dp(8)))


# ---------- écrans ----------

class PullRefresh(ScrollView):
    """Pull-to-refresh : en haut de la liste, si l'user tire vers le bas de plus
    de 30 % de la hauteur d'écran, on déclenche on_refresh (une fois par geste)."""
    def __init__(self, **kw):
        super().__init__(**kw)
        self.on_refresh = None
        self._pull = 0.0
        self._fired = False

    def on_touch_down(self, touch):
        self._pull = 0.0
        self._fired = False
        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        from kivy.core.window import Window
        if self.scroll_y >= 0.999 and touch.dy < 0:  # en haut, on tire vers le bas
            self._pull += -touch.dy
            if not self._fired and self._pull > 0.30 * Window.height:
                self._fired = True
                if self.on_refresh:
                    self.on_refresh()
        return super().on_touch_move(touch)


class RoomCard(BoxLayout):
    """Carte room (visuel pour l'instant) : emoji + nom + nombre de lampes."""
    def __init__(self, app, room, index=0, **kw):
        super().__init__(size_hint_y=None, height=dp(72), spacing=dp(10),
                         padding=(dp(10), dp(6)), **kw)
        with self.canvas.before:
            Color(*(C_CARD_A if index % 2 else C_CARD_B))
            self._bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(10)])
        self.bind(pos=self._upd, size=self._upd)
        self.add_widget(Label(text=room.get("emoji") or "🚪", font_size="26sp",
                              size_hint_x=None, width=dp(48), color=C_TEXT))
        self.add_widget(Label(text=f"{room.get('name', '')}\n{len(room.get('bulbs', []))} {tr(app.lang, 'lamps')}",
                              halign="left", valign="middle", color=C_TEXT))

    def _upd(self, *a):
        self._bg.pos = self.pos
        self._bg.size = self.size


class MainScreen(Screen):
    def build(self, app):
        from kivy.factory import Factory
        self.app = app
        root = BoxLayout(orientation="vertical", spacing=0)

        # header : titre + status (plus de boutons refresh/all on/off)
        head = BoxLayout(size_hint_y=None, height=dp(56), spacing=dp(6),
                         padding=(dp(12), 0, dp(12), 0))
        with head.canvas.before:
            Color(*C_HEADER)
            head._bg = Rectangle(pos=head.pos, size=head.size)
            Color(0, 0, 0, 0.4)
            head._line = Rectangle(pos=head.pos, size=(head.width, dp(1)))
        head.bind(pos=lambda w, p: setattr(w._bg, "pos", p) or setattr(w._line, "pos", (p[0], p[1])))
        head.bind(size=lambda w, s: (setattr(w._bg, "size", s), setattr(w._line, "size", (s[0], dp(1)))))
        title = Label(text=tr(app.lang, "title"), bold=True, font_size="18sp",
                      size_hint_x=None, width=dp(128), color=C_TEXT)
        head.add_widget(title)
        self.status = Label(text="—", size_hint_x=1, color=C_SUB)
        head.add_widget(self.status)
        root.add_widget(head)

        # onglets Rooms / Lights (Rooms par défaut)
        tabs = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(6), padding=(dp(8), 0))
        self.tab_rooms = Factory.YButton(text="🚪 " + tr(app.lang, "tab_rooms"))
        self.tab_lights = Factory.YButton(text="💡 " + tr(app.lang, "tab_lights"))
        self.tab_rooms.bind(on_release=lambda *a: app.set_tab("rooms"))
        self.tab_lights.bind(on_release=lambda *a: app.set_tab("lights"))
        tabs.add_widget(self.tab_rooms); tabs.add_widget(self.tab_lights)
        root.add_widget(tabs)

        # contenu (liste) avec pull-to-refresh
        self.list_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(6),
                                  padding=(dp(8), dp(8)))
        self.list_box.bind(minimum_height=self.list_box.setter("height"))
        self.sv = PullRefresh(size_hint_y=1.0)
        self.sv.on_refresh = lambda: app.ctrl.scan()
        self.sv.add_widget(self.list_box)
        root.add_widget(self.sv)

        # barre du bas
        bottom = BoxLayout(size_hint_y=None, height=dp(58), spacing=dp(8), padding=(dp(8), dp(8)))
        addb = Factory.YButton(text=tr(app.lang, "add_lamp"))
        addb.bind(on_release=lambda *a: app.go("add"))
        setb = Factory.YButton(text=tr(app.lang, "settings"))
        setb.bind(on_release=lambda *a: app.go("settings"))
        bottom.add_widget(addb); bottom.add_widget(setb)
        root.add_widget(bottom)
        self.add_widget(root)
        return root

    def refresh_ui(self):
        from kivy.factory import Factory
        app = self.app
        self.list_box.clear_widgets()
        if app.tab == "rooms":
            rooms = load_config().get("rooms", [])
            for i, r in enumerate(rooms):
                self.list_box.add_widget(RoomCard(app, r, index=i))
            # bouton "+" carré en bas de la liste des rooms
            plus = Factory.YButton(text="＋", size_hint=(None, None), size=(dp(56), dp(56)))
            plus.bind(on_release=lambda *a: app.go("add"))
            row = BoxLayout(size_hint_y=None, height=dp(72), padding=(dp(8), dp(8)))
            row.add_widget(Widget())
            row.add_widget(plus)
            row.add_widget(Widget())
            self.list_box.add_widget(row)
            self.status.text = f"{len(rooms)} {tr(app.lang, 'rooms')}"
        else:
            cards = [c for c in app.ctrl.list_cards() if c["online"]]
            for i, c in enumerate(cards):
                self.list_box.add_widget(BulbCard(app, c, index=i))
            self.status.text = f"{len(cards)} {tr(app.lang, 'lamps')}"
        # état visuel des onglets
        self.tab_rooms.canvas.before.clear()
        self.tab_lights.canvas.before.clear()
        sel = C_CARD_SEL if app.tab == "rooms" else C_BTN
        with self.tab_rooms.canvas.before:
            Color(*sel)
            RoundedRectangle(pos=self.tab_rooms.pos, size=self.tab_rooms.size, radius=[dp(8)])
        sel = C_CARD_SEL if app.tab == "lights" else C_BTN
        with self.tab_lights.canvas.before:
            Color(*sel)
            RoundedRectangle(pos=self.tab_lights.pos, size=self.tab_lights.size, radius=[dp(8)])


class DetailScreen(Screen):
    def open(self, host):
        self.host = host
        self.app.refresh_detail()
        self.manager.current = "detail"

    def build(self, app):
        from kivy.factory import Factory
        self.app = app
        self._syncing = False
        root = BoxLayout(orientation="vertical", spacing=0)

        top = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8), padding=(dp(10), 0))
        with top.canvas.before:
            Color(*C_HEADER)
            top._bg = Rectangle(pos=top.pos, size=top.size)
        top.bind(pos=lambda w, p: setattr(w._bg, "pos", p), size=lambda w, s: setattr(w._bg, "size", s))
        back = Factory.YButton(text=tr(app.lang, "back"), size_hint_x=None, width=dp(96))
        back.bind(on_release=lambda *a: app.go("main"))
        top.add_widget(back)
        self.title = Label(text="", bold=True, font_size="18sp", color=C_TEXT)
        top.add_widget(self.title)
        editb = Factory.YButton(text="✏️", size_hint_x=None, width=dp(48))
        editb.bind(on_release=lambda *a: self.start_edit())
        top.add_widget(editb)
        root.add_widget(top)

        sv = ScrollView(size_hint_y=1.0)
        col = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(12),
                        size_hint_y=None)
        col.bind(minimum_height=col.setter("height"))
        sv.add_widget(col)
        root.add_widget(sv)
        self.add_widget(root)
        self._col = col

        self.sub = Label(text="", color=C_SUB, size_hint_y=None, height=dp(26), halign="left")
        col.add_widget(self.sub)

        self.edit_box = BoxLayout(size_hint_y=None, height=0, spacing=dp(6), opacity=0)
        self.name_input = TextInput(multiline=False, size_hint_x=1)
        saveb = Factory.YButton(text=tr(app.lang, "save"), size_hint_x=None, width=dp(76))
        saveb.bind(on_release=lambda *a: self.save_name())
        self.edit_box.add_widget(self.name_input); self.edit_box.add_widget(saveb)
        col.add_widget(self.edit_box)

        prow = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        prow.add_widget(Label(text=tr(app.lang, "power"), size_hint_x=0.35, color=C_TEXT))
        self.power_sw = Switch(size_hint_x=0.65)
        self.power_sw.bind(active=lambda s, v: self._on_power(v))
        prow.add_widget(self.power_sw)
        col.add_widget(prow)

        col.add_widget(Label(text=tr(app.lang, "brightness"), size_hint_y=None, height=dp(24),
                              color=C_TEXT, halign="left"))
        self.bright = Slider(min=1, max=100, value=50, size_hint_y=None, height=dp(44))
        self._bright_ev = None
        self.bright.bind(value=lambda s, v: self._debounce_bright(v))
        col.add_widget(self.bright)
        self.bright_lbl = Label(text="50%", size_hint_y=None, height=dp(22), color=C_SUB)
        col.add_widget(self.bright_lbl)

        # 2e : température (slider dégradé kelvin)
        col.add_widget(Label(text=tr(app.lang, "ct") + " (K)", size_hint_y=None, height=dp(24),
                              color=C_TEXT, halign="left"))
        self.ct = CTSlider(value=2700, size_hint_y=None, height=dp(44))
        self._ct_ev = None
        self.ct.bind(value=lambda s, v: self._debounce_ct(v))
        col.add_widget(self.ct)
        self.ct_lbl = Label(text="2700K", size_hint_y=None, height=dp(22), color=C_SUB)
        col.add_widget(self.ct_lbl)

        # 3e : roue de couleur
        col.add_widget(Label(text=tr(app.lang, "color"), size_hint_y=None, height=dp(24),
                              color=C_TEXT, halign="left"))
        wheel_path = wheel_png(os.path.join(yeelume.CONFIG_DIR, "wheel.png"))
        self.wheel = ColorWheel(wheel_path, size_hint=(None, None), size=(dp(230), dp(230)))
        self.wheel.on_pick = lambda hx: app.ctrl.set_color(self.host, hx)
        wheel_box = BoxLayout(size_hint_y=None, height=dp(230))
        wheel_box.add_widget(Label(size_hint_x=1))
        wheel_box.add_widget(self.wheel)
        wheel_box.add_widget(Label(size_hint_x=1))
        col.add_widget(wheel_box)
        return root

    def _on_power(self, v):
        if not self._syncing:
            self.app.ctrl.set_power(self.host, v)

    def _debounce_bright(self, v):
        if self._syncing:
            return
        if self._bright_ev:
            self._bright_ev.cancel()
        self._bright_ev = Clock.schedule_once(lambda *a: self.app.ctrl.set_bright(self.host, int(v)), 0.35)
        self.bright_lbl.text = f"{int(v)}%"

    def _debounce_ct(self, v):
        if self._syncing:
            return
        if self._ct_ev:
            self._ct_ev.cancel()
        self._ct_ev = Clock.schedule_once(lambda *a: self.app.ctrl.set_ct(self.host, int(v)), 0.35)
        self.ct_lbl.text = f"{int(v)}K"

    def start_edit(self):
        c = self.app.ctrl.card(self.host) or {}
        self.name_input.text = c.get("name", "")
        self.edit_box.height = dp(44)
        self.edit_box.opacity = 1

    def save_name(self):
        self.app.ctrl.rename(self.host, self.name_input.text)
        self.edit_box.height = 0
        self.edit_box.opacity = 0

    def refresh(self):
        app = self.app
        c = app.ctrl.card(self.host) or {}
        self.title.text = c.get("name", self.host)
        self.sub.text = f"{tr(app.lang, 'host')}: {c.get('host')} · {tr(app.lang, 'model')}: {c.get('model') or '?'}"
        self._syncing = True
        try:
            self.power_sw.active = bool(c.get("power"))
            self.bright.value = c.get("bright") or 50
            self.ct.value = c.get("ct") or 2700
            # ne pas écraser la pastille centrale juste après un pick utilisateur
            # (sinon elle "revient" vers la couleur rapportée par la lampe)
            if c.get("hex") and time.time() - self.wheel._last_pick > 1.5:
                self.wheel.set_center(c["hex"])
        finally:
            self._syncing = False
        self.bright_lbl.text = f"{c.get('bright') or 50}%"
        self.ct_lbl.text = f"{c.get('ct') or 2700}K"


class SettingsScreen(Screen):
    def build(self, app):
        from kivy.factory import Factory
        self.app = app
        root = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
        top = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
        with top.canvas.before:
            Color(*C_HEADER)
            top._bg = Rectangle(pos=top.pos, size=top.size)
        top.bind(pos=lambda w, p: setattr(w._bg, "pos", p), size=lambda w, s: setattr(w._bg, "size", s))
        back = Factory.YButton(text=tr(app.lang, "back"), size_hint_x=None, width=dp(96))
        back.bind(on_release=lambda *a: app.go("main"))
        top.add_widget(back)
        top.add_widget(Label(text=tr(app.lang, "settings"), bold=True, font_size="18sp", color=C_TEXT))
        root.add_widget(top)
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        row.add_widget(Label(text=tr(app.lang, "language"), size_hint_x=0.4, color=C_TEXT))
        self.spinner = Spinner(text="English" if app.lang == "en" else "Français",
                               values=("English", "Français"), size_hint_x=0.6)
        self.spinner.bind(text=lambda s, v: app.set_language("en" if v == "English" else "fr"))
        row.add_widget(self.spinner)
        root.add_widget(row)
        root.add_widget(Label(text="", size_hint_y=1))
        self.add_widget(root)
        return root


class AddScreen(Screen):
    def build(self, app):
        from kivy.factory import Factory
        self.app = app
        root = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
        top = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
        with top.canvas.before:
            Color(*C_HEADER)
            top._bg = Rectangle(pos=top.pos, size=top.size)
        top.bind(pos=lambda w, p: setattr(w._bg, "pos", p), size=lambda w, s: setattr(w._bg, "size", s))
        back = Factory.YButton(text=tr(app.lang, "back"), size_hint_x=None, width=dp(96))
        back.bind(on_release=lambda *a: app.go("main"))
        top.add_widget(back)
        top.add_widget(Label(text=tr(app.lang, "add_lamp"), bold=True, font_size="18sp", color=C_TEXT))
        root.add_widget(top)
        root.add_widget(Label(text=tr(app.lang, "add_hint"), color=C_SUB,
                              size_hint_y=None, height=dp(110)))
        scan = Factory.YButton(text=tr(app.lang, "scan_lan"), size_hint_y=None, height=dp(52))
        scan.bind(on_release=lambda *a: app.ctrl.scan())
        root.add_widget(scan)
        root.add_widget(Label(text="", size_hint_y=1))
        self.add_widget(root)
        return root


class YeeLumeApp(App):
    def build(self):
        self.lang = load_config().get("language") or "en"
        self.tab = "rooms"  # l'app s'ouvre sur l'onglet Rooms
        self.ctrl = BulbController(on_change=lambda *a: Clock.schedule_once(self.on_change, 0))
        self.sm = ScreenManager()
        self.main_scr = MainScreen(name="main")
        self.main_scr.build(self)
        self.detail_scr = DetailScreen(name="detail")
        self.detail_scr.build(self)
        self.settings_scr = SettingsScreen(name="settings")
        self.settings_scr.build(self)
        self.add_scr = AddScreen(name="add")
        self.add_scr.build(self)
        self.sm.add_widget(self.main_scr)
        self.sm.add_widget(self.detail_scr)
        self.sm.add_widget(self.settings_scr)
        self.sm.add_widget(self.add_scr)
        Clock.schedule_once(lambda *a: self.ctrl.scan(), 0.5)
        return self.sm

    def on_change(self, *a):
        if self.sm.current == "main":
            self.main_scr.refresh_ui()
        elif self.sm.current == "detail":
            self.refresh_detail()

    def open_detail(self, host):
        self.detail_scr.open(host)

    def refresh_detail(self):
        self.detail_scr.refresh()

    def go(self, name):
        self.sm.current = name
        if name == "main":
            self.main_scr.refresh_ui()

    def set_tab(self, tab):
        self.tab = tab
        if self.sm.current == "main":
            self.main_scr.refresh_ui()

    def set_language(self, lang):
        self.lang = lang
        cfg = load_config()
        cfg["language"] = lang
        save_config(cfg)
        self.sm.clear_widgets()
        self.main_scr = MainScreen(name="main"); self.main_scr.build(self)
        self.detail_scr = DetailScreen(name="detail"); self.detail_scr.build(self)
        self.settings_scr = SettingsScreen(name="settings"); self.settings_scr.build(self)
        self.add_scr = AddScreen(name="add"); self.add_scr.build(self)
        self.sm.add_widget(self.main_scr); self.sm.add_widget(self.detail_scr)
        self.sm.add_widget(self.settings_scr); self.sm.add_widget(self.add_scr)
        self.sm.current = "settings"


if __name__ == "__main__":
    YeeLumeApp().run()
