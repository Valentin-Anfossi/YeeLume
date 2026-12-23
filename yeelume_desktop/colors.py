"""Colour helpers shared by the model and the backend."""

import math

from yeelume import STRIP_CT_OFFSET_K

from .utils import int_or


def kelvin_to_rgb(k):
    """Approximation de Tanner Helland : Kelvin -> (r, g, b) 0-255."""
    t = max(1000, min(40000, k)) / 100.0
    if t <= 66:
        r = 255.0
    else:
        r = 329.698727446 * ((t - 60) ** -0.1332047592)
    if t <= 66:
        g = 99.4708025861 * math.log(t) - 161.1195681661
    else:
        g = 288.1221695283 * ((t - 60) ** -0.0755148492)
    if t >= 66:
        b = 255.0
    elif t <= 19:
        b = 0.0
    else:
        b = 138.5177312231 * math.log(t - 10) - 305.0447927307
    clamp = lambda x: max(0, min(255, int(round(x))))
    return clamp(r), clamp(g), clamp(b)


def display_hex(p):
    """Couleur d'affichage : en mode CT (color_mode=1) on calcule le blanc depuis
    la température (Kelvin→RGB), sinon on prend le rgb brut."""
    if int_or(p.get("color_mode"), 0) == 1:
        ct = int_or(p.get("ct"), 4000)
        if str(p.get("model") or "").startswith("strip"):
            ct += STRIP_CT_OFFSET_K   # même décalage que l'émulation d'envoi
        r, g, b = kelvin_to_rgb(ct)
        return f"#{r:02X}{g:02X}{b:02X}"
    v = p.get("rgb")
    return f"#{int(v):06X}" if v not in (None, "") else "#FFFFFF"
