#!/usr/bin/env python3
"""
rule_loader.py - Load custom rules from user config.

Loads custom_rule() function from ~/.config/dunst-tap/rules.py
"""

import os
import sys
from collections.abc import Callable
from importlib import import_module, reload
from pathlib import Path

try:
    from textual import log
except ImportError:
    from logzero import logger as log

from dunst_common import Notification

CustomRuleFn = Callable[[Notification], Notification | None]

CONFIG_DIR = Path.home() / ".config" / "dunst-tap"
DEFAULT_RULES_PATH = CONFIG_DIR / "rules.py"


def get_rules_path() -> Path:
    """
    Get the path to the rules file.

    Priority:
    1. DUNST_TAP_RULES env var
    2. ./rules.py (current working directory)
    3. ~/.config/dunst-tap/rules.py
    """
    if env_path := os.environ.get("DUNST_TAP_RULES"):
        return Path(env_path)

    cwd_rules = Path.cwd() / "rules.py"
    if cwd_rules.exists():
        return cwd_rules

    return DEFAULT_RULES_PATH


def _passthrough(notification: Notification) -> Notification:
    """Default passthrough rule - keeps everything unchanged."""
    return notification


def _get_method(dotpath: str) -> Callable:
    """Import and return a method from a dotpath like 'module.submodule.func'."""
    module_path, method_name = dotpath.rsplit(".", 1)
    module = import_module(module_path)
    return getattr(module, method_name)


def load_custom_rule(path: Path | None = None, force_reload: bool = False) -> CustomRuleFn:
    """
    Load custom_rule function from user's rules.py file.

    Args:
        path: Path to rules file. If None, uses get_rules_path().
        force_reload: If True, reload the module from disk even if cached.

    Returns:
        The custom_rule function, or a passthrough if not found.
    """
    if path is None:
        path = get_rules_path()

    if not path.exists():
        log.debug(f"No custom rules at {path}, using passthrough")
        return _passthrough

    log.info(f"Loading custom rules from {path}")

    parent_dir = str(path.parent)
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

    module_name = path.stem

    # Force reload if requested
    if force_reload and module_name in sys.modules:
        log.info(f"Reloading module '{module_name}' from disk")
        reload(sys.modules[module_name])

    dotpath = f"{module_name}.custom_rule"

    fn = _get_method(dotpath)
    log.info(f"Loaded custom_rule from {path}")
    return fn
