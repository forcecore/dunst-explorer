#!/usr/bin/env python3
"""
rule_loader.py - Load custom rules from user config.

Loads custom_rule() function from ~/.config/dunst-tap/rules.py
"""

import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

from logzero import logger as log

from dunst_common import Notification

CustomRuleFn = Callable[[Notification], Notification | None]

CONFIG_DIR = Path.home() / ".config" / "dunst-tap"
DEFAULT_RULES_PATH = CONFIG_DIR / "rules.py"
TEMPLATE_PATH = Path(__file__).resolve().parent / "rules.example.py"
RULES_MODULE_NAME = "dunst_tap_rules"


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


def create_rules_file(path: Path) -> None:
    """Create a rules file at path from the shipped template."""
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(TEMPLATE_PATH, path)
    log.info(f"Created rules file {path} from {TEMPLATE_PATH}")


def load_custom_rule(path: Path | None = None) -> CustomRuleFn:
    """
    Load custom_rule function from user's rules.py file.

    Every call executes the file in a fresh module, so a failed load leaves the
    previously returned function intact.

    Args:
        path: Path to rules file. If None, uses get_rules_path().

    Returns:
        The custom_rule function, or a passthrough if the file does not exist.
    """
    if path is None:
        path = get_rules_path()

    if not path.exists():
        log.debug(f"No custom rules at {path}, using passthrough")
        return _passthrough

    log.info(f"Loading custom rules from {path}")

    # Let the rules file import its sibling modules
    parent_dir = str(path.parent)
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

    module = ModuleType(RULES_MODULE_NAME)
    module.__file__ = str(path)
    sys.modules[RULES_MODULE_NAME] = module
    exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)

    fn = module.custom_rule
    log.info(f"Loaded custom_rule from {path}")
    return fn
