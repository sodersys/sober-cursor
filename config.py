"""Config file: ~/.config/sober-cursor/config.json."""

import json
import os
from dataclasses import dataclass
from pathlib import Path

APP = "sober-cursor"
HERE = Path(__file__).resolve().parent
PATH = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / APP / "config.json"

DEFAULTS = {
    "hotkey": "F8",
    "match": "sober",
    "hide_real_cursor": False,
    "lock_on_right_drag": True,
    "lock_real_cursor": True,
    "selected": "default",
    "api_key": "",
    "cursors": {"default": "builtin:crosshair"},
}


class ConfigError(Exception):
    pass


@dataclass
class Cursor:
    name: str
    asset_id: int | None = None
    image: Path | None = None
    hotspot: tuple[int, int] | None = None  # None = image centre


def _cursor(name, value):
    """A cursor is an asset ID, a PNG path, or {"id"/"image", "hotspot"}."""
    entry = value if isinstance(value, dict) else (
        {"id": value} if type(value) is int else {"image": value})
    asset_id, image, hotspot = (entry.get(k) for k in ("id", "image", "hotspot"))
    if type(asset_id) is int and asset_id > 0 and image is None:
        pass
    elif asset_id is None and isinstance(image, str) and image:
        if image.startswith("builtin:"):
            image = HERE / "examples" / f"{image.removeprefix('builtin:')}.png"
        else:  # relative to the config file
            image = PATH.parent / Path(image).expanduser()
    else:
        raise ConfigError(f"{PATH}: cursor {name!r} needs an asset ID or a PNG path")
    if hotspot is not None:
        if (not isinstance(hotspot, list) or len(hotspot) != 2
                or any(type(v) is not int for v in hotspot)):
            raise ConfigError(f"{PATH}: cursor {name!r}: hotspot must be [x, y]")
        hotspot = tuple(hotspot)
    return Cursor(name, asset_id, image, hotspot)


class Config:
    def __init__(self):
        if not PATH.exists():
            self._write(DEFAULTS)
            print(f"Created {PATH}")
        self.load()

    def load(self):
        try:
            data = json.loads(PATH.read_text())
        except (OSError, ValueError) as exc:
            raise ConfigError(f"{PATH}: {exc}") from exc
        if not isinstance(data, dict):
            raise ConfigError(f"{PATH}: must be a JSON object")
        values = {}
        for key, default in DEFAULTS.items():
            values[key] = data.get(key, default)
            if type(values[key]) is not type(default):
                raise ConfigError(f"{PATH}: {key} must be a {type(default).__name__}")
        if not values["match"]:
            raise ConfigError(f"{PATH}: match is empty")
        self.hotkey = values["hotkey"]
        self.match = values["match"]
        self.hide_real_cursor = values["hide_real_cursor"]
        self.lock_on_right_drag = values["lock_on_right_drag"]
        self.lock_real_cursor = values["lock_real_cursor"]
        self.selected = values["selected"]
        self.api_key = os.environ.get("ROBLOX_API_KEY") or values["api_key"]
        self.cursors = {n: _cursor(n, v) for n, v in values["cursors"].items()}
        self._data = data

    def set(self, key, value):
        self.load()  # keep edits made by hand while we were running
        self._data[key] = value
        self._save()

    def add_cursor(self, name, value):
        _cursor(name, value)
        self.load()
        self._data.setdefault("cursors", dict(DEFAULTS["cursors"]))[name] = value
        self._save()

    def remove_cursor(self, name):
        self.load()
        self._data.get("cursors", {}).pop(name, None)
        self._save()

    def _save(self):
        self._write(self._data)
        self.load()

    @staticmethod
    def _write(data):
        # Owner-only, because it can hold an API key.
        PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        tmp.replace(PATH)
