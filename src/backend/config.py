from pathlib import Path
import tomllib

from backend.paths import config_file
from backend.performance import DEFAULT_PROFILE, PROFILES, Profile

DEFAULT_CONFIG = {
    "user_model_config": {
        "matcher": {"name": "jinaai/jina-clip-v2", "source": "hugging_face", "backend": "jina"},
        "vision": {"name": "qwen3-vl:2b-instruct", "source": "ollama"},
        "note_generation": {"name": "qwen3:4b-instruct-2507-q4_K_M", "source": "ollama"},
        # Same model as note_generation by default: tagging needs no extra download.
        "tagger": {"name": "qwen3:4b-instruct-2507-q4_K_M", "source": "ollama"},
    }
}


_HEADER = """\
# EssentialSpace settings.
#
# [performance] profile: how hard the models may push the machine.
#   "gentle"   (default) shares the work between GPU and CPU so the desktop stays smooth; slower
#   "cpu"      leaves the GPU to the desktop entirely; slowest
#   "balanced" whole GPU in short bursts; fast, may stutter briefly
#   "fast"     GPU flat out; fastest, the desktop can stutter
#
# [user_model_config.*]: the models. Change one and the app downloads it on next start.
"""


def _config_text(models: dict, performance: str) -> str:
    """The whole config file. Only our simple shape (tables of strings), so no TOML library needed."""
    lines = [_HEADER, "[performance]", f'profile = "{performance}"', ""]
    for key, spec in models.items():
        lines.append(f"[user_model_config.{key}]")
        lines.extend(f'{field} = "{value}"' for field, value in spec.items())
        lines.append("")
    return "\n".join(lines)


class ConfigParser:
    def __init__(self, path: Path | None = None):
        self.config_path: Path = path or config_file()
        self._models: dict
        self._performance: str

        self.parse()

    def parse(self):
        if not self.config_path.exists():
            self.config_path.write_text(
                _config_text(DEFAULT_CONFIG["user_model_config"], DEFAULT_PROFILE), encoding="utf-8")
        with open(self.config_path, "rb") as file:
            config = tomllib.load(file)
        # Keys missing from an older config.toml fall back to the defaults.
        self._models = {**DEFAULT_CONFIG["user_model_config"], **config.get("user_model_config", {})}
        name = config.get("performance", {}).get("profile", DEFAULT_PROFILE)
        self._performance = name if name in PROFILES else DEFAULT_PROFILE

    def get_models(self):
        return self._models

    def get_performance(self) -> Profile:
        return PROFILES[self._performance]

    def set_performance(self, name: str) -> None:
        if name not in PROFILES:
            raise ValueError(f"Unknown performance profile {name!r}; choose from {', '.join(PROFILES)}")
        self._performance = name
        self.config_path.write_text(_config_text(self._models, name), encoding="utf-8")
