"""Configuration defaults, normalization, migrations and persistence."""

import json
import os

from yeelume_core.paths import CONFIG_DIR, CONFIG_PATH
from .identity import normalize_yeelight_id


DEFAULT_CONFIG = {
    "bulbs": [],            # [{"ip", "id" local, "yeelight_id" SSDP, "name"}]
    "rooms": [],            # [{"name": "Salon", "bulbs": ["192.168.1.40", ...]}]
    "scenes": [],           # [{"name": "New scene", ...}] — future actions de scene
    "subnets": "auto",      # "auto" ou ["192.168.1.0/24", ...]
    "effect": "smooth",     # smooth | sudden
    "duration": 400,        # ms pour les transitions "smooth"
    "language": "en",       # langue de l'UI (défaut anglais si rien de choisi)
}


SCENE_VERSION = 3
STEP_DELAY_MIN_MS = 1000
STEP_DELAY_MAX_MS = 60000


def _config_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _config_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "on", "yes")
    return bool(value)


def _normalize_color(color):
    if isinstance(color, str):
        color = {"mode": "rgb", "value": color}
    if not isinstance(color, dict):
        color = {}
    if color.get("mode") == "ct":
        return {"mode": "ct", "value": max(1700, min(6500, _config_int(color.get("value"), 4000)))}
    value = color.get("value", "#FFFFFF")
    if isinstance(value, int):
        value = f"#{value:06X}"
    value = str(value)
    if not value.startswith("#"):
        value = "#" + value
    try:
        value = f"#{int(value.lstrip('#'), 16):06X}"
    except ValueError:
        value = "#FFFFFF"
    return {"mode": "rgb", "value": value.upper()}


def normalize_scene(scene, index=0, rooms=None, bulbs=None):
    """Normalise une scene v3 et migre les anciens champs Simple/Timed."""
    rooms = rooms or []
    bulbs = bulbs or []
    s = dict(scene) if isinstance(scene, dict) else {}
    name = str(s.get("name") or "New scene").strip() or "New scene"
    s["name"] = name
    s["id"] = str(s.get("id") or f"scene:{name}")
    version = _config_int(s.get("version"), SCENE_VERSION)
    raw_mode = str(s.get("mode") or "preset")
    s["mode"] = "preset" if raw_mode == "simple" else raw_mode

    target = s.get("target")
    if isinstance(target, str):
        # Les premières versions pouvaient stocker directement un nom de room
        # ou une IP. On détecte les deux avant de converger vers un ID opaque.
        legacy_id = target
        if any(legacy_id in (r.get("id"), r.get("name")) for r in rooms):
            target = {"type": "room", "id": legacy_id}
        elif any(legacy_id in (b.get("id"), b.get("ip")) for b in bulbs):
            target = {"type": "light", "id": legacy_id}
        else:
            target = {"type": "room" if rooms else "light", "id": legacy_id}
    target = dict(target) if isinstance(target, dict) else {}
    target_type = target.get("type") or (
        "light" if target.get("host") or target.get("ip") else ("room" if rooms else "light"))
    target_id = (target.get("id") or target.get("name") or
                 target.get("host") or target.get("ip") or "")
    # MIGRATION : accepter les anciens targets basés sur un nom ou une IP.
    if target_type == "room":
        for room in rooms:
            if target_id in (room.get("id"), room.get("name")):
                target_id = room.get("id") or room.get("name")
                break
    elif target_type == "light":
        for bulb in bulbs:
            if target_id in (bulb.get("id"), bulb.get("ip"), bulb.get("yeelight_id")):
                target_id = bulb.get("id") or bulb.get("ip")
                break
    if not target_id:
        if target_type == "room" and rooms:
            target_id = rooms[0].get("id") or rooms[0].get("name", "")
        elif bulbs:
            target_type = "light"
            target_id = bulbs[0].get("id") or bulbs[0].get("ip", "")
    target["type"] = target_type
    target["id"] = target_id
    target.pop("name", None)
    target.pop("host", None)
    target.pop("ip", None)
    s["target"] = target

    raw_preset = s.get("preset")
    if not isinstance(raw_preset, dict):
        raw_preset = s.get("simple")       # legacy v2
    preset = dict(raw_preset) if isinstance(raw_preset, dict) else {}
    preset["on"] = _config_bool(preset.get("on"), True)
    preset["color"] = _normalize_color(preset.get("color"))
    preset["brightness"] = max(1, min(100, _config_int(preset.get("brightness"), 100)))
    s["preset"] = preset
    s.pop("simple", None)

    # Timed v3 : une liste ordonnée de steps. Les anciennes timelines ne sont
    # volontairement pas converties : leur liste de steps repart vide.
    raw_steps = s.get("steps")
    steps = []
    used_step_ids = set()
    if isinstance(raw_steps, (list, tuple)):
        for i, raw in enumerate(raw_steps):
            step = dict(raw) if isinstance(raw, dict) else {}
            step_id = str(step.get("id") or f"{s['id']}:step:{i}")
            if step_id in used_step_ids:
                step_id = f"{step_id}:{i}"
            used_step_ids.add(step_id)
            step["id"] = step_id
            step["on"] = _config_bool(step.get("on"), preset["on"])
            step["brightness"] = max(1, min(100, _config_int(
                step.get("brightness"), preset["brightness"])))
            step["color"] = _normalize_color(step.get("color") or preset["color"])
            step["delay"] = max(STEP_DELAY_MIN_MS, min(
                STEP_DELAY_MAX_MS,
                _config_int(step.get("delay"), STEP_DELAY_MIN_MS)))
            steps.append(step)
    s["steps"] = steps
    s.pop("timeline", None)
    s.pop("timed", None)

    raw_playback = s.get("playback")
    playback = dict(raw_playback) if isinstance(raw_playback, dict) else {}
    playback["on_manual"] = playback.get("on_manual", "stop")
    legacy_repeat = _config_bool(playback.get("repeat"), False)
    end_mode = playback.get("end_mode")
    if end_mode == "pingpong":
        end_mode = "hold"       # le nouveau modèle ne conserve que Hold/Repeat
    if end_mode not in ("hold", "repeat"):
        end_mode = "repeat" if legacy_repeat else "hold"
    playback["end_mode"] = end_mode
    # Ancien champ conservé comme miroir pour les configs v1.
    playback["repeat"] = end_mode == "repeat"
    s["playback"] = playback
    s["version"] = max(version, SCENE_VERSION)
    return s


def normalize_config(cfg):
    """Ajoute les IDs et les défauts de scenes, y compris aux vieux configs."""
    out = dict(cfg)
    bulbs = []
    for i, raw in enumerate(cfg.get("bulbs") or []):
        bulb = dict(raw) if isinstance(raw, dict) else {"ip": str(raw)}
        bulb["id"] = str(bulb.get("id") or f"bulb:{bulb.get('ip', i)}")
        # ID matériel SSDP, distinct de l'ID local utilisé par les scenes.
        yeelight_id = normalize_yeelight_id(bulb.get("yeelight_id"))
        if yeelight_id:
            bulb["yeelight_id"] = yeelight_id
        else:
            bulb.pop("yeelight_id", None)
        bulbs.append(bulb)
    rooms = []
    for i, raw in enumerate(cfg.get("rooms") or []):
        room = dict(raw) if isinstance(raw, dict) else {"name": str(raw)}
        room["id"] = str(room.get("id") or f"room:{room.get('name', i)}")
        room["bulbs"] = list(room.get("bulbs") or [])
        rooms.append(room)
    scenes = []
    used_ids = set()
    for i, raw in enumerate(cfg.get("scenes") or []):
        scene = normalize_scene(raw, i, rooms, bulbs)
        if scene["id"] in used_ids:
            scene["id"] = f"{scene['id']}:{i}"
        used_ids.add(scene["id"])
        scenes.append(scene)
    out["bulbs"] = bulbs
    out["rooms"] = rooms
    out["scenes"] = scenes
    return out


def load_config(config_path=None):
    """Load and normalize config, with an optional path for compatibility callers."""
    path = CONFIG_PATH if config_path is None else config_path
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        cfg = {}
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg)
    return normalize_config(merged)


def save_config(cfg, config_dir=None, config_path=None):
    """Normalize and save config, with optional paths for compatibility callers."""
    directory = CONFIG_DIR if config_dir is None else config_dir
    path = CONFIG_PATH if config_path is None else config_path
    os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(normalize_config(cfg), f, indent=2, ensure_ascii=False)
