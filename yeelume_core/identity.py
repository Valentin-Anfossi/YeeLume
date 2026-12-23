"""Local opaque IDs and Yeelight hardware identity normalization."""

import uuid


def new_id(prefix):
    """Identifiant opaque local pour une scene, une room ou une lampe."""
    return f"{prefix}_{uuid.uuid4().hex}"


def normalize_yeelight_id(value):
    """Normalise l'ID matériel SSDP sans confondre avec l'ID local YeeLume."""
    value = str(value or "").strip().lower()
    if not value:
        return None
    if value.startswith("0x"):
        return value
    # Certains firmwares peuvent omettre le préfixe ; conserver les zéros.
    if all(c in "0123456789abcdef" for c in value):
        return "0x" + value
    return value
