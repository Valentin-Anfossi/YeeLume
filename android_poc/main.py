"""POC Android YeeLume — UI Kivy (packagée en APK avec buildozer, voir buildozer.spec).

Test desktop :  python3 main.py
Build APK   :  buildozer android debug   (voir README.md)
Logique dans controller.py (pur Python, réutilise yeelight.py tel quel).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kivy.app import App
from kivy.clock import Clock
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.slider import Slider
from kivy.uix.switch import Switch

from controller import BulbController


class BulbRow(BoxLayout):
    def __init__(self, ctrl, host, name, power, bright, **kw):
        super().__init__(size_hint_y=None, height=64, spacing=10, padding=8, **kw)
        self.ctrl = ctrl
        self.host = host
        self.add_widget(Label(text=f"{name}\n{host}", size_hint_x=0.5, halign="left"))
        sw = Switch(active=power, size_hint_x=0.25)
        sw.bind(active=lambda s, v: ctrl.set_power(host, v))
        self.add_widget(sw)
        sl = Slider(min=1, max=100, value=bright, size_hint_x=0.25)
        sl.bind(value=lambda s, v: ctrl.set_bright(host, int(v)))
        self.add_widget(sl)


class YeeLumeApp(App):
    def build(self):
        self.ctrl = BulbController(on_change=lambda *a: Clock.schedule_once(self.refresh_ui, 0))
        root = BoxLayout(orientation="vertical", padding=8, spacing=8)

        head = BoxLayout(size_hint_y=None, height=52, spacing=8)
        head.add_widget(Label(text="💡 YeeLume", bold=True, font_size="20sp",
                              size_hint_x=None, width=140))
        scan = Button(text="🔄 Scan", size_hint_x=None, width=110)
        scan.bind(on_release=lambda *a: self.ctrl.scan())
        head.add_widget(scan)
        self.status = Label(text="—", size_hint_x=1)
        head.add_widget(self.status)
        root.add_widget(head)

        self.list_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=6)
        self.list_box.bind(minimum_height=self.list_box.setter("height"))
        root.add_widget(ScrollView(size_hint_y=1.0))
        root.children[-1].add_widget(self.list_box)

        Clock.schedule_once(lambda *a: self.ctrl.scan(), 0.5)
        return root

    def refresh_ui(self, *a):
        self.list_box.clear_widgets()
        rows = self.ctrl.list_bulbs()
        for host, name, power, bright in rows:
            self.list_box.add_widget(BulbRow(self.ctrl, host, name, power, bright))
        self.status.text = f"{len(rows)} lampe(s)"


if __name__ == "__main__":
    YeeLumeApp().run()
