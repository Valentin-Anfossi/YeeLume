"""Colour helpers exposed by the original core module."""

# Les strips n'ont pas de mode CT : on émule par une couleur RGB,
# avec un décalage de +1000 K sinon ils paraissent trop chauds vs les ampoules.
STRIP_CT_OFFSET_K = 1000


def kelvin_to_rgb(k):
    """Approximation de Tanner Helland : Kelvin -> (r, g, b) 0-255."""
    import math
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
    return (max(0, min(255, int(r))), max(0, min(255, int(g))), max(0, min(255, int(b))))
