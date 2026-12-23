"""Persistence and validation of user-defined scenes."""

from yeelume import (
    SCENE_VERSION,
    load_config,
    new_id,
    normalize_scene,
    save_config,
)


class SceneStore:
    """CRUD operations for scenes, independent from their runtime execution."""

    def __init__(self, *, notify_q, translate):
        self._notify_q = notify_q
        self._tr = translate

    def scenes(self):
        # Copy dictionaries so callers cannot mutate persisted scenes directly.
        return [dict(scene) for scene in load_config().get("scenes", [])]

    def _save_scenes(self, scenes):
        cfg = load_config()
        cfg["scenes"] = scenes
        save_config(cfg)

    def createScene(self):
        cfg = load_config()
        scenes = cfg.setdefault("scenes", [])
        base = "New scene"
        existing = {str(scene.get("name", "")).casefold() for scene in scenes}
        name = base
        suffix = 2
        while name.casefold() in existing:
            name = f"{base} {suffix}"
            suffix += 1
        scenes.append({
            "id": new_id("scene"),
            "name": name,
            "version": SCENE_VERSION,
            "mode": "preset",
        })
        self._save_scenes(scenes)
        self._notify_q.put(("status", self._tr("scene_created", name=name)))
        return len(scenes) - 1

    def newStepId(self):
        return new_id("step")

    def renameScene(self, index, name):
        name = (name or "").strip()
        cfg = load_config()
        scenes = cfg.get("scenes", [])
        if not name or index < 0 or index >= len(scenes):
            return False
        folded = name.casefold()
        if any(
            index != other_index
            and str(scene.get("name", "")).casefold() == folded
            for other_index, scene in enumerate(scenes)
        ):
            self._notify_q.put(("status", self._tr("scene_exists", name=name)))
            return False
        scenes[index]["name"] = name
        self._save_scenes(scenes)
        self._notify_q.put(("status", self._tr("scene_renamed", name=name)))
        return True

    def updateScene(self, scene_id, data):
        """Save a QML draft without allowing its scene identity to change."""
        cfg = load_config()
        scenes = cfg.get("scenes", [])
        for index, existing in enumerate(scenes):
            if existing.get("id") != scene_id:
                continue
            merged = dict(existing)
            merged.update(dict(data))
            name = str(merged.get("name") or "").strip()
            if not name:
                self._notify_q.put((
                    "status", self._tr("scene_name_required")
                ))
                return False
            folded = name.casefold()
            if any(
                other.get("id") != scene_id
                and str(other.get("name", "")).casefold() == folded
                for other in scenes
            ):
                self._notify_q.put(("status", self._tr("scene_exists", name=name)))
                return False
            merged["name"] = name
            merged["id"] = existing["id"]
            merged["version"] = existing.get("version", SCENE_VERSION)
            requested_mode = str(
                merged.get("mode") or existing.get("mode") or "preset"
            )
            if requested_mode == "simple":
                requested_mode = "preset"
            if requested_mode not in ("preset", "timed", "music"):
                requested_mode = existing.get("mode", "preset")
            merged["mode"] = requested_mode
            scenes[index] = normalize_scene(
                merged, index, cfg.get("rooms", []), cfg.get("bulbs", [])
            )
            self._save_scenes(scenes)
            return True
        return False
