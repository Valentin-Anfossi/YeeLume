#!/usr/bin/env python3
"""Vérifie le namespace v2 et le partage des chemins config/tokens."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent


def read_paths(env, code):
    output = subprocess.check_output(
        [sys.executable, "-c", code], cwd=ROOT, env=env, text=True
    )
    return json.loads(output)


with tempfile.TemporaryDirectory(prefix="yl-paths-") as tmp:
    home = Path(tmp)
    old_config = home / ".config" / "yeelume" / "config.json"
    old_config.parent.mkdir(parents=True)
    old_config.write_text(json.dumps({"bulbs": [{"ip": "192.0.2.1"}]}))
    old_token = home / ".config" / "yeelume" / "tokens" / "old.json"
    old_token.parent.mkdir(parents=True)
    old_token.write_text(json.dumps({"token": "00"}))

    env = os.environ.copy()
    env["HOME"] = tmp
    env.pop("XDG_CONFIG_HOME", None)
    env.pop("YEELUME_CONFIG_DIR", None)
    paths = read_paths(env, """
import json
import provision
import yeelume
print(json.dumps({
    "config_path": yeelume.CONFIG_PATH,
    "token_dir": provision.TOKEN_DIR,
    "token_path": provision.token_path("abc"),
    "bulbs": yeelume.load_config()["bulbs"],
}))
""")
    expected_dir = home / ".config" / "yeelume" / "v2"
    assert paths["config_path"] == str(expected_dir / "config.json"), paths
    assert paths["token_dir"] == str(expected_dir / "tokens"), paths
    assert paths["token_path"] == str(expected_dir / "tokens" / "yeelume-abc.json"), paths
    assert paths["bulbs"] == [], "L'ancienne config ne doit pas être rechargée"
    assert old_config.exists() and old_token.exists(), "Les anciens fichiers ne doivent pas être supprimés"
    print("PASS clean slate v2: ancienne config et ancien token ignorés")

    custom = home / "custom-config"
    env["YEELUME_CONFIG_DIR"] = str(custom)
    paths = read_paths(env, """
import json
from yeelume_core import paths
print(json.dumps({
    "config_dir": paths.CONFIG_DIR,
    "config_path": paths.CONFIG_PATH,
    "token_dir": paths.TOKEN_DIR,
}))
""")
    assert paths == {
        "config_dir": str(custom),
        "config_path": str(custom / "config.json"),
        "token_dir": str(custom / "tokens"),
    }, paths
    print("PASS YEELUME_CONFIG_DIR partagé par la config et les tokens")

print("ALL PATH TESTS PASSED")
