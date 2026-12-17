"""JSON persistence for designs, best scores and the player profile (ADR 0005)."""

from __future__ import annotations

import os
import re
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from torque.domain.design import VehicleDesign

SCORES_SCHEMA_VERSION = 1
_SAFE_NAME = re.compile(r"[^A-Za-z0-9_\-]+")
_WINDOWS_RESERVED = frozenset(
    ["CON", "PRN", "AUX", "NUL"]
    + [f"COM{i}" for i in range(1, 10)]
    + [f"LPT{i}" for i in range(1, 10)]
)
"""File names Windows refuses, whatever the extension."""


class PersistenceError(RuntimeError):
    """A file could not be read or parsed."""


def default_data_dir() -> Path:
    env = os.environ.get("TORQUE_HOME")
    return Path(env).expanduser() if env else Path.home() / ".torque"


def safe_name(name: str) -> str:
    cleaned = _SAFE_NAME.sub("_", name.strip()).strip("_")
    if cleaned.upper() in _WINDOWS_RESERVED:
        cleaned += "_"
    return cleaned or "untitled"


class DesignRepository:
    """Stores designs as ``<root>/<name>.json``."""

    def __init__(self, root: Path) -> None:
        self._root = root

    @property
    def root(self) -> Path:
        return self._root

    def path_for(self, name: str) -> Path:
        return self._root / f"{safe_name(name)}.json"

    def save(self, design: VehicleDesign) -> Path:
        self._root.mkdir(parents=True, exist_ok=True)
        path = self.path_for(design.name)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(design.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(path)
        return path

    def load(self, name: str) -> VehicleDesign:
        return load_design_file(self.path_for(name))

    def list_names(self) -> list[str]:
        if not self._root.is_dir():
            return []
        return sorted(p.stem for p in self._root.glob("*.json"))

    def delete(self, name: str) -> None:
        self.path_for(name).unlink(missing_ok=True)


def load_design_file(path: Path) -> VehicleDesign:
    try:
        return VehicleDesign.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as exc:
        raise PersistenceError(f"cannot load design {path}: {exc}") from exc


def load_builtin_designs() -> list[VehicleDesign]:
    """Starter designs shipped inside the package (``torque/assets/designs``)."""
    root = resources.files("torque") / "assets" / "designs"
    designs = []
    for entry in sorted(root.iterdir(), key=lambda e: e.name):
        if entry.name.endswith(".json"):
            designs.append(VehicleDesign.model_validate_json(entry.read_text(encoding="utf-8")))
    return designs


class ScoreEntry(BaseModel):
    distance_m: float
    time_s: float
    achieved_at: datetime


class _ScoreFile(BaseModel):
    schema_version: int = SCORES_SCHEMA_VERSION
    best: dict[str, ScoreEntry] = Field(default_factory=dict)


class ScoreRepository:
    """Best distance per (design name, terrain seed), stored in one JSON file."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._data = self._read()

    @staticmethod
    def key(design_name: str, seed: int) -> str:
        return f"{safe_name(design_name)}@{seed}"

    def best(self, design_name: str, seed: int) -> ScoreEntry | None:
        return self._data.best.get(self.key(design_name, seed))

    def record(self, design_name: str, seed: int, distance_m: float, time_s: float) -> bool:
        """Store the result if it beats the previous best. Return True when it is a new best."""
        current = self.best(design_name, seed)
        if current is not None and current.distance_m >= distance_m:
            return False
        self._data.best[self.key(design_name, seed)] = ScoreEntry(
            distance_m=distance_m, time_s=time_s, achieved_at=datetime.now(UTC)
        )
        self._write()
        return True

    def _read(self) -> _ScoreFile:
        if not self._path.exists():
            return _ScoreFile()
        try:
            data = _ScoreFile.model_validate_json(self._path.read_text(encoding="utf-8"))
        except (OSError, ValidationError) as exc:
            raise PersistenceError(f"cannot load scores {self._path}: {exc}") from exc
        if data.schema_version > SCORES_SCHEMA_VERSION:
            raise PersistenceError(f"scores schema v{data.schema_version} is not supported")
        return data

    def _write(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(self._data.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(self._path)


NICKNAME_MAX = 24
_NICKNAME = re.compile(r"[^\w\- .]+")


def clean_nickname(name: str) -> str:
    """Letters, digits, ``_ - .`` and single spaces, at most :data:`NICKNAME_MAX` long."""
    cleaned = " ".join(_NICKNAME.sub("", name).split())
    return cleaned[:NICKNAME_MAX].strip()


class Profile(BaseModel):
    """Who is playing: the name on shared challenges."""

    nickname: str = ""


class ProfileRepository:
    """The local player's :class:`Profile`, stored in one JSON file (created on first use)."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self.profile = self._read()

    def set_nickname(self, name: str) -> str:
        self.profile = self.profile.model_copy(update={"nickname": clean_nickname(name)})
        self.save()
        return self.profile.nickname

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(self.profile.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(self._path)

    def _read(self) -> Profile:
        if not self._path.exists():
            return Profile()
        try:
            return Profile.model_validate_json(self._path.read_text(encoding="utf-8"))
        except OSError, ValidationError:
            return Profile()  # a broken profile is not worth refusing to start over
