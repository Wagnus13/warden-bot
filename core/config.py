"""
config.json = bot-wide stuff (allowed servers, avatar, status, links) + defaults for new servers.
Each server gets its own copy in data/guilds/<id>.json, so a test server never touches the real one.
"""
import copy
import json
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
RULES_PATH = ROOT / "rules.json"
GUILDS_DIR = ROOT / "data" / "guilds"
PRESETS_DIR = ROOT / "presets"


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


class GuildConfig:

    def __init__(self, path: Path, data: dict):
        self.path = path
        self.data = data
        self._lock = threading.Lock()

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        with self._lock:
            self.data[key] = value
            self.save()

    def save(self):
        _write(self.path, self.data)

    @property
    def punishments(self) -> dict:
        return {int(k): v for k, v in self.data.get("punishments", {}).items()}

    @property
    def severe_punishments(self) -> dict:
        return {int(k): v for k, v in self.data.get("severe_punishments", {}).items()}

    @property
    def filter_words(self) -> list:
        # mild level (kept as "words" so older files still load)
        return self.data.setdefault("filter", {}).setdefault("words", [])

    @property
    def severe_words(self) -> list:
        return self.data.setdefault("filter", {}).setdefault("severe", [])

    @property
    def light_words(self) -> list:
        return self.data.setdefault("filter", {}).setdefault("light", [])

    def words(self, level: str) -> list:
        return {"severe": self.severe_words, "mild": self.filter_words, "light": self.light_words}[level]

    def set_words(self, lists: dict):
        # a word can only be in one level, the most severe one wins
        flt = self.data.setdefault("filter", {})
        seen = set()
        for level, key in (("severe", "severe"), ("mild", "words"), ("light", "light")):
            words = [w for w in lists.get(level, self.words(level)) if w not in seen]
            seen.update(words)
            flt[key] = words
        self.save()

    @property
    def rules(self) -> dict:
        return self.data.setdefault("rules", copy.deepcopy(_read(RULES_PATH)))


class Settings:
    def __init__(self, path: Path = CONFIG_PATH, guilds_dir: Path = GUILDS_DIR):
        self.path = path
        self.guilds_dir = guilds_dir
        self.data = _read(path)
        self._guilds = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        _write(self.path, self.data)

    @property
    def allowed_guilds(self) -> set:
        return {int(g) for g in self.data.get("allowed_guild_ids", [])}

    def is_allowed(self, guild_id) -> bool:
        allowed = self.allowed_guilds
        return not allowed or int(guild_id) in allowed

    def guild_path(self, guild_id) -> Path:
        return self.guilds_dir / f"{int(guild_id)}.json"

    def exists(self, guild_id) -> bool:
        return self.guild_path(guild_id).is_file()

    def guild(self, guild_id) -> GuildConfig:
        guild_id = int(guild_id)
        cfg = self._guilds.get(guild_id)
        if cfg is None:
            path = self.guild_path(guild_id)
            if path.is_file():
                data = _read(path)
                # fill in settings added after this file was created
                for key, value in self.data.get("defaults", {}).items():
                    data.setdefault(key, copy.deepcopy(value))
            else:
                data = copy.deepcopy(self.data.get("defaults", {}))
                data["rules"] = _read(RULES_PATH)
            cfg = GuildConfig(path, data)
            if not path.is_file():
                cfg.save()
            self._guilds[guild_id] = cfg
        return cfg

    def preset(self, guild_id) -> dict:
        path = PRESETS_DIR / f"{int(guild_id)}.json"
        return _read(path) if path.is_file() else {}
