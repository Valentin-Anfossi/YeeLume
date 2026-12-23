"""Configuration paths shared by the core library and provisioning.

The ``v2`` namespace is a clean slate: configs and tokens created by older
versions are ignored instead of being migrated or reused.
"""

import os

CONFIG_NAMESPACE = "v2"


def _default_config_dir():
    """Return the first writable XDG config directory, with a cwd fallback."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    home = os.path.expanduser("~")
    candidates = []
    if xdg:
        candidates.append(os.path.join(xdg, "yeelume", CONFIG_NAMESPACE))
    candidates.append(os.path.join(home, ".config", "yeelume", CONFIG_NAMESPACE))
    candidates.append(os.path.join(os.getcwd(), ".yeelume-config", CONFIG_NAMESPACE))

    for candidate in candidates:
        try:
            os.makedirs(candidate, exist_ok=True)
            probe = os.path.join(candidate, ".writable")
            with open(probe, "w", encoding="utf-8") as file:
                file.write("ok")
            os.remove(probe)
            return candidate
        except OSError:
            continue
    return candidates[0]


CONFIG_DIR = os.environ.get("YEELUME_CONFIG_DIR") or _default_config_dir()
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
TOKEN_DIR = os.path.join(CONFIG_DIR, "tokens")
