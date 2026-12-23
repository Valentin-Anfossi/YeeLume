"""Small shared helpers for the desktop UI."""

def int_or(v, default):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default
