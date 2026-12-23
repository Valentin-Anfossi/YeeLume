#!/usr/bin/env python3
"""Compatibility exports for the original :mod:`yeelume` module.

The implementation lives in :mod:`yeelume_core`.  This facade remains while
existing callers and harnesses import from ``yeelume`` or override its
``CONFIG_DIR``/``CONFIG_PATH`` module globals.
"""

from yeelume_core import config as _config
from yeelume_core.colors import STRIP_CT_OFFSET_K, kelvin_to_rgb
from yeelume_core.config import (
    DEFAULT_CONFIG,
    SCENE_VERSION,
    STEP_DELAY_MAX_MS,
    STEP_DELAY_MIN_MS,
    _config_bool,
    _config_int,
    _normalize_color,
    normalize_config,
    normalize_scene,
)
from yeelume_core.discovery import (
    SSDP_GROUP,
    SSDP_PORT,
    SSDP_TIMEOUT,
    _discovery_record,
    _merge_discovery_records,
    _parse_ssdp_response,
    default_subnets,
    discover,
    discover_ssdp,
    local_ipv4s,
    reconcile_bulbs,
    scan_hosts,
)
from yeelume_core.identity import new_id, normalize_yeelight_id
from yeelume_core.paths import CONFIG_DIR, CONFIG_PATH
from yeelume_core.protocol import (
    Bulb,
    BulbError,
    COMMAND_INTERVAL_SECONDS,
    CommandRateLimiter,
    CommandSuperseded,
    DEFAULT_PORT,
    PROPS_ALL,
    PROPS_STATE,
    _CALL_BACKGROUND,
    _CALL_CANCEL_CHECK,
    _CALL_SEND_LOCK,
    _COMMAND_LIMITERS,
    _COMMAND_LIMITERS_LOCK,
    _command_limiter_for,
    call_background,
    call_cancellation,
    reset_command_rate_limiters,
)


def load_config():
    """Keep the legacy module-level ``CONFIG_PATH`` override working."""
    return _config.load_config(CONFIG_PATH)


def save_config(cfg):
    """Keep the legacy module-level ``CONFIG_DIR``/``CONFIG_PATH`` overrides working."""
    _config.save_config(cfg, CONFIG_DIR, CONFIG_PATH)
