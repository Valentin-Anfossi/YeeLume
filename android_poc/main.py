"""YeeLume Android — UI Kivy (packagée en APK avec buildozer, voir buildozer.spec).

Test desktop :  python3 main.py
Build APK   :  ./build.sh android debug deploy run   (voir README.md)
Logique dans controller.py (pur Python, réutilise yeelume.py tel quel).

Écrans : main (liste des lampes) / detail (lightcard) / settings / add.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kivy.app import App
from kivy.clock import Clock
from kivy.graphics import Color, Ellipse
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.screenmanager import Screen, ScreenManager
from kivy.uix.slider import Slider
from kivy.uix.spinner import Spinner
from kivy.uix.switch import Switch
from kivy.uix.textinput import TextInput
from kivy.metrics import dp

from controller import BulbController
from yeelume import load_config, save_config

# ---------- traductions (mêmes clés que la desktop) ----------
TR = {
    "en": {
        "title": "💡 YeeLume", "refresh": "🔄", "all_on": "All ON", "all_off": "All OFF",
        "lamps": "lamp(s)", "no_bulbs": "No bulbs yet — scan or add one",
        "on": "on", "off": "off", "offline": "offline",
        "add_lamp": "＋ Add lamp", "settings": "⚙ Settings",
        "back": "← Back", "brightness": "Brightness", "color": "Color",
        "ct": "White temp", "name": "Name", "save": "Save", "cancel": "Cancel",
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
        "back": "← Retour", "brightness": "Luminosité", "color": "Couleur",
        "ct": "Température", "name": "Nom", "save": "OK", "cancel": "Annuler",
        "language": "Langue", "scan_lan": "🔄 Scanner le réseau",
        "add_hint": "Le scan trouve les Yeelight déjà sur ce WiFi.\n"
                    "Pour une ampoule neuve (provisioning softAP), connecte d'abord ce téléphone "
                    "au WiFi de l'ampoule (yeelink-*), puis reviens et scanne.",
        "power": "Alimentation", "host": "Adresse", "model": "Modèle",
    },
}

PRESET_COLORS = ["#FFFFFF", "#FF3B30", "#FF9500", "#FFE135", "#34C759",
                 "#32ADE6", "#5856D6", "#AF52DE", "#FF2D95"]


def tr(lang, key):
    return TR.get(lang, TR["en"]).get(key, key)


class DotButton(Button):
    """Pastille lumineuse cliquable : or + halo quand allumée, grise sinon."""
    def __init__(self, on, **kw):
        super().__init__(size_hint=(None, None), size=(dp(46), dp(46)),
                         background_color=(0, 0, 0, 0), **kw)
        self.on = on
        with self.canvas.before:
            if on:
                Color(1.0, 0.84, 0.0, 0.35)
                self._glow = Ellipse(pos=self.pos, size=self.size)
            Color(1.0, 0.88, 0.21, 1.0) if on else Color(0.29, 0.31, 0.35, 1.0)
            self._dot = Ellipse(pos=(0, 0), size=(16, 16))
        self.bind(pos=self._upd, size=self._upd)

    def _upd(self, *a):
        cx = self.x + self.width / 2
        cy = self.y + self.height / 2
        self._dot.pos = (cx - 8, cy - 8)
        if hasattr(self, "_glow"):
            self._glow.pos = (self.x, self.y)
            self._glow.size = (self.width, self.height)


class BulbCard(BoxLayout):
    """Ligne de la liste : pastille (toggle on/off) + corps (ouvre la lightcard)."""
    def __init__(self, app, card, **kw):
        super().__init__(size_hint_y=None, height=dp(64), spacing=6, padding=(dp(8), dp(4)), **kw)
        self.app = app
        self.host = card["host"]
        self.card = card
        dot = DotButton(on=card["power"] and card["online"])
        dot.bind(on_release=lambda *a: app.ctrl.toggle_power(self.host))
        self.add_widget(dot)
        sub = f"{card['host']} · " + (tr(app.lang, "offline") if not card["online"] else
              (tr(app.lang, "on") + f" · {card['bright']}%" if card["power"] else tr(app.lang, "off")))
        body = Button(text=f"{card['name']}\n{sub}", halign="left", valign="middle",
                      background_color=(0.16, 0.18, 0.22, 1), color=(0.93, 0.93, 0.93, 1))
        body.bind(on_release=lambda *a: app.open_detail(self.host))
        self.add_widget(body)


class MainScreen(Screen):
    def build(self, app):
        self.app = app
        root = BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(8))

        # header : titre à gauche, status + refresh/all on/all off à droite
        head = BoxLayout(size_hint_y=None, height=dp(52), spacing=6)
        head.add_widget(Label(text=tr(app.lang, "title"), bold=True, font_size="20sp",
                              size_hint_x=None, width=dp(150), color=(0.95, 0.95, 0.95, 1)))
        self.status = Label(text="—", size_hint_x=1, color=(0.56, 0.64, 0.75, 1))
        head.add_widget(self.status)
        rb = Button(text=tr(app.lang, "refresh"), size_hint_x=None, width=dp(52))
        rb.bind(on_release=lambda *a: app.ctrl.scan())
        ob = Button(text=tr(app.lang, "all_on"), size_hint_x=None, width=dp(76))
        ob.bind(on_release=lambda *a: app.ctrl.all_on())
        fb = Button(text=tr(app.lang, "all_off"), size_hint_x=None, width=dp(76))
        fb.bind(on_release=lambda *a: app.ctrl.all_off())
        head.add_widget(rb); head.add_widget(ob); head.add_widget(fb)
        root.add_widget(head)

        # liste des lampes
        self.list_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=6)
        self.list_box.bind(minimum_height=self.list_box.setter("height"))
        sv = ScrollView(size_hint_y=1.0)
        sv.add_widget(self.list_box)
        root.add_widget(sv)
        self.empty = Label(text=tr(app.lang, "no_bulbs"), color=(0.56, 0.64, 0.75, 1))
        root.add_widget(self.empty)

        # barre du bas : add lamp + settings
        bottom = BoxLayout(size_hint_y=None, height=dp(54), spacing=8)
        addb = Button(text=tr(app.lang, "add_lamp"))
        addb.bind(on_release=lambda *a: app.go("add"))
        setb = Button(text=tr(app.lang, "settings"))
        setb.bind(on_release=lambda *a: app.go("settings"))
        bottom.add_widget(addb); bottom.add_widget(setb)
        root.add_widget(bottom)
        self.add_widget(root)
        return root

    def refresh_ui(self):
        app = self.app
        self.list_box.clear_widgets()
        cards = [c for c in app.ctrl.list_cards() if c["online"]]
        for c in cards:
            self.list_box.add_widget(BulbCard(app, c))
        self.empty.text = tr(app.lang, "no_bulbs") if not cards else ""
        self.status.text = f"{len(cards)} {tr(app.lang, 'lamps')}"


class DetailScreen(Screen):
    def open(self, host):
        self.host = host
        self.app.refresh_detail()
        self.manager.current = "detail"

    def build(self, app):
        self.app = app
        root = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(10))
        top = BoxLayout(size_hint_y=None, height=dp(48), spacing=8)
        back = Button(text=tr(app.lang, "back"), size_hint_x=None, width=dp(90))
        back.bind(on_release=lambda *a: app.go("main"))
        top.add_widget(back)
        self.title = Label(text="", bold=True, font_size="18sp", color=(0.95, 0.95, 0.95, 1))
        top.add_widget(self.title)
        editb = Button(text="✏️", size_hint_x=None, width=dp(48))
        editb.bind(on_release=lambda *a: self.start_edit())
        top.add_widget(editb)
        root.add_widget(top)

        self.sub = Label(text="", color=(0.56, 0.64, 0.75, 1), size_hint_y=None, height=dp(30))
        root.add_widget(self.sub)

        # édition du nom (cachée par défaut)
        self.edit_box = BoxLayout(size_hint_y=None, height=dp(44), spacing=6)
        self.name_input = TextInput(multiline=False, size_hint_x=1)
        saveb = Button(text=tr(app.lang, "save"), size_hint_x=None, width=dp(70))
        saveb.bind(on_release=lambda *a: self.save_name())
        self.edit_box.add_widget(self.name_input); self.edit_box.add_widget(saveb)
        self.edit_box.height = 0
        self.edit_box.opacity = 0
        root.add_widget(self.edit_box)

        self._syncing = False  # guard : évite la boucle refresh -> bind -> commande
        prow = BoxLayout(size_hint_y=None, height=dp(48), spacing=8)
        prow.add_widget(Label(text=tr(app.lang, "power"), size_hint_x=0.35,
                              color=(0.85, 0.85, 0.85, 1)))
        self.power_sw = Switch(size_hint_x=0.65)
        self.power_sw.bind(active=lambda s, v: self._on_power(v))
        prow.add_widget(self.power_sw)
        root.add_widget(prow)

        root.add_widget(Label(text=tr(app.lang, "brightness"), size_hint_y=None, height=dp(26),
                              color=(0.85, 0.85, 0.85, 1)))
        self.bright = Slider(min=1, max=100, value=50, size_hint_y=None, height=dp(40))
        self._bright_ev = None
        self.bright.bind(value=lambda s, v: self._debounce_bright(v))
        root.add_widget(self.bright)
        self.bright_lbl = Label(text="50%", size_hint_y=None, height=dp(24),
                                color=(0.56, 0.64, 0.75, 1))
        root.add_widget(self.bright_lbl)

        root.add_widget(Label(text=tr(app.lang, "color"), size_hint_y=None, height=dp(26),
                              color=(0.85, 0.85, 0.85, 1)))
        colors = BoxLayout(size_hint_y=None, height=dp(44), spacing=6)
        for hx in PRESET_COLORS:
            b = Button(text="", background_color=(*(self._hex(hx)), 1))
            b.bind(on_release=lambda *a, c=hx: app.ctrl.set_color(self.host, c))
            colors.add_widget(b)
        root.add_widget(colors)

        root.add_widget(Label(text=tr(app.lang, "ct") + " (K)", size_hint_y=None, height=dp(26),
                              color=(0.85, 0.85, 0.85, 1)))
        self.ct = Slider(min=1700, max=6500, value=2700, step=50, size_hint_y=None, height=dp(40))
        self._ct_ev = None
        self.ct.bind(value=lambda s, v: self._debounce_ct(v))
        root.add_widget(self.ct)
        self.ct_lbl = Label(text="2700K", size_hint_y=None, height=dp(24),
                            color=(0.56, 0.64, 0.75, 1))
        root.add_widget(self.ct_lbl)

        root.add_widget(Label(text="", size_hint_y=1))  # ressort
        self.add_widget(root)
        return root

    @staticmethod
    def _hex(hx):
        v = int(hx.lstrip("#"), 16)
        return ((v >> 16) / 255.0, ((v >> 8) & 0xFF) / 255.0, (v & 0xFF) / 255.0)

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
        self.edit_box.height = 44
        self.edit_box.opacity = 1

    def save_name(self):
        self.app.ctrl.rename(self.host, self.name_input.text)
        self.edit_box.height = 0
        self.edit_box.opacity = 0

    def _on_power(self, v):
        if not self._syncing:
            self.app.ctrl.set_power(self.host, v)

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
        finally:
            self._syncing = False
        self.bright_lbl.text = f"{c.get('bright') or 50}%"
        self.ct_lbl.text = f"{c.get('ct') or 2700}K"


class SettingsScreen(Screen):
    def build(self, app):
        self.app = app
        root = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(10))
        top = BoxLayout(size_hint_y=None, height=dp(48), spacing=8)
        back = Button(text=tr(app.lang, "back"), size_hint_x=None, width=dp(90))
        back.bind(on_release=lambda *a: app.go("main"))
        top.add_widget(back)
        top.add_widget(Label(text=tr(app.lang, "settings"), bold=True, font_size="18sp",
                             color=(0.95, 0.95, 0.95, 1)))
        root.add_widget(top)
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=8)
        row.add_widget(Label(text=tr(app.lang, "language"), size_hint_x=0.4,
                             color=(0.85, 0.85, 0.85, 1)))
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
        self.app = app
        root = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(10))
        top = BoxLayout(size_hint_y=None, height=dp(48), spacing=8)
        back = Button(text=tr(app.lang, "back"), size_hint_x=None, width=dp(90))
        back.bind(on_release=lambda *a: app.go("main"))
        top.add_widget(back)
        top.add_widget(Label(text=tr(app.lang, "add_lamp"), bold=True, font_size="18sp",
                             color=(0.95, 0.95, 0.95, 1)))
        root.add_widget(top)
        root.add_widget(Label(text=tr(app.lang, "add_hint"), color=(0.75, 0.78, 0.82, 1),
                              size_hint_y=None, height=dp(120)))
        scan = Button(text=tr(app.lang, "scan_lan"), size_hint_y=None, height=dp(52))
        scan.bind(on_release=lambda *a: app.ctrl.scan())
        root.add_widget(scan)
        root.add_widget(Label(text="", size_hint_y=1))
        self.add_widget(root)
        return root


class YeeLumeApp(App):
    def build(self):
        self.lang = load_config().get("language") or "en"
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

    def set_language(self, lang):
        self.lang = lang
        cfg = load_config()
        cfg["language"] = lang
        save_config(cfg)
        # re-render les écrans avec la nouvelle langue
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
