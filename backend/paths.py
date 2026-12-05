"""Where GabiOS looks on this machine.

Every user-specific location derives from three roots. Defaults follow the current Windows account,
so a fresh install needs no configuration. To move things, set GABIOS_HOME / GABIOS_WORKSPACE /
GABIOS_VAULT, or write data/paths.json as {"home": "...", "workspace": "...", "vault": "..."}.
"""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _configured():
    try:
        return json.loads((ROOT / 'data' / 'paths.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


_CONFIG = _configured()


def _pick(env, key, default):
    value = os.environ.get(env) or _CONFIG.get(key)
    return Path(value) if value else default


HOME = _pick('GABIOS_HOME', 'home', Path.home())
WORKSPACE = _pick('GABIOS_WORKSPACE', 'workspace', HOME / 'GabiWorkspace')
VAULT = _pick('GABIOS_VAULT', 'vault', WORKSPACE / 'Ai Hafıza' / 'Gabi')
LOCAL = HOME / 'AppData' / 'Local'


def owner_name():
    """How the interface greets its owner, from data/profile.json {"display_name": "..."}; empty when unset."""
    try:
        return str(json.loads((ROOT / 'data' / 'profile.json').read_text(encoding='utf-8')).get('display_name', '')).strip()
    except (OSError, ValueError, AttributeError):
        return ''


def home(*parts):
    """A path under the user's home folder, as a Windows-style string."""
    return str(HOME.joinpath(*parts))


def workspace(*parts):
    """A path under the workspace folder, as a Windows-style string."""
    return str(WORKSPACE.joinpath(*parts))
