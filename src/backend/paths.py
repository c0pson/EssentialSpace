"""Where EssentialSpace keeps its files, per user and per platform.

An installed app can't write next to its own code, so:

    config.toml          Linux: ~/.config/EssentialSpace/        (XDG_CONFIG_HOME)
                         Windows: %APPDATA%\\EssentialSpace\\
                         macOS: ~/Library/Application Support/EssentialSpace/
    essential_space.db   Linux: ~/.local/share/EssentialSpace/   (XDG_DATA_HOME)
                         Windows: %LOCALAPPDATA%\\EssentialSpace\\
                         macOS: ~/Library/Application Support/EssentialSpace/

Files from before this layout (config.toml and essential_space.db in the source
checkout) are copied over once, the first time the new location is empty.
"""
from pathlib import Path
import os
import shutil
import sys

APP_DIR_NAME = "EssentialSpace"

# The source checkout root (only meaningful when running from a clone, for the one-time migration).
_SOURCE_ROOT = Path(__file__).resolve().parent.parent.parent


def _base(kind: str) -> Path:
    home = Path.home()
    if sys.platform == "win32":
        env = "APPDATA" if kind == "config" else "LOCALAPPDATA"
        return Path(os.environ.get(env) or home / "AppData" / ("Roaming" if kind == "config" else "Local"))
    if sys.platform == "darwin":
        return home / "Library" / "Application Support"
    env, default = ("XDG_CONFIG_HOME", ".config") if kind == "config" else ("XDG_DATA_HOME", ".local/share")
    return Path(os.environ.get(env) or home / default)


def config_dir() -> Path:
    path = _base("config") / APP_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def data_dir() -> Path:
    path = _base("data") / APP_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def _migrated(target: Path, legacy_name: str) -> Path:
    legacy = _SOURCE_ROOT / legacy_name
    if not target.exists() and legacy.is_file():
        shutil.copy2(legacy, target)  # copy, not move: the old file stays as a backup
    return target


def config_file() -> Path:
    return _migrated(config_dir() / "config.toml", "config.toml")


def database_file() -> Path:
    return _migrated(data_dir() / "essential_space.db", "essential_space.db")
