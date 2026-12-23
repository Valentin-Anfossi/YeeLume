#!/usr/bin/env python3
"""Tests du SceneStore et de ses wrappers Backend."""

import os
import queue
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TMP = tempfile.TemporaryDirectory(prefix="yl-scene-store-")
os.environ["YEELUME_CONFIG_DIR"] = TMP.name
os.environ["YEELUME_COMMAND_INTERVAL_SECONDS"] = "0"

import yeelume
from yeelume_desktop.scene_store import SceneStore

yeelume.CONFIG_DIR = TMP.name
yeelume.CONFIG_PATH = os.path.join(TMP.name, "config.json")


def translate(key, **kwargs):
    return key


yeelume.save_config({"bulbs": [], "rooms": [], "scenes": []})
notifications = queue.Queue()
store = SceneStore(notify_q=notifications, translate=translate)

first_index = store.createScene()
second_index = store.createScene()
assert (first_index, second_index) == (0, 1)
scenes = store.scenes()
assert [scene["name"] for scene in scenes] == ["New scene", "New scene 2"]
assert scenes[0]["id"] != scenes[1]["id"]
assert store.newStepId() != store.newStepId()
assert store.newStepId().startswith("step_")
print("PASS createScene and newStepId")

copied = store.scenes()
copied[0]["name"] = "Mutation locale"
assert store.scenes()[0]["name"] == "New scene"
assert not store.renameScene(0, "New scene 2")
assert not store.renameScene(0, "")
assert not store.renameScene(99, "Invalid")
assert store.renameScene(0, "Soir")
print("PASS copy isolation and rename validation")

scene_id = store.scenes()[0]["id"]
assert not store.updateScene(scene_id, {"name": "New scene 2"})
assert not store.updateScene(scene_id, {"name": " "})
draft = dict(store.scenes()[0])
draft.update({"name": "Soir", "mode": "simple", "id": "other-id", "version": 999})
assert store.updateScene(scene_id, draft)
updated = store.scenes()[0]
assert updated["id"] == scene_id
assert updated["version"] == yeelume.SCENE_VERSION
assert updated["mode"] == "preset"
print("PASS updateScene validation, normalization and identity preservation")

# Vérifie les wrappers publics du Backend.
from PySide6.QtCore import QCoreApplication
import yeelume_qml as yq

app = QCoreApplication([])
yeelume.save_config({"bulbs": [], "rooms": [], "scenes": []})
backend = yq.Backend()
backend._ui_timer.stop()
backend._notify_timer.stop()
index = backend.createScene()
assert index == 0 and len(backend.scenes()) == 1
scene_id = backend.scenes()[0]["id"]
assert backend.renameScene(index, "Backend scene")
assert backend.updateScene(scene_id, {"name": "Backend scene", "mode": "preset"})
assert backend.scenes()[0]["name"] == "Backend scene"
assert backend.newStepId().startswith("step_")
backend._pool.shutdown(wait=False)
print("PASS Backend scene store wrappers")

print("ALL SCENE STORE TESTS PASSED")
