"""JSON persistence for designs, best scores and the player profile (ADR 0005)."""

from __future__ import annotations

import logging
import os
import re
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

from pydantic import BaseModel, Field

from torque.domain.design import VehicleDesign

log = logging.getLogger(__name__)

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

    def exists(self, name: str) -> bool:
        """Whether saving under ``name`` would replace a file ("My car" is "My_car" on disk)."""
        return self.path_for(name).exists()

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
    except (OSError, ValueError) as exc:  # ValueError: bad JSON, bad content or bad UTF-8
        raise PersistenceError(f"cannot load design {path}: {exc}") from exc


FIRST_DESIGN = "starter_buggy"


def load_builtin_designs() -> list[VehicleDesign]:
    """Starter designs shipped inside the package (``torque/assets/designs``): the one the
    game opens with first, then the rest by name."""
    root = resources.files("torque") / "assets" / "designs"
    designs = []
    for entry in root.iterdir():
        if entry.name.endswith(".json"):
            designs.append(VehicleDesign.model_validate_json(entry.read_text(encoding="utf-8")))
    return sorted(designs, key=lambda d: (d.name != FIRST_DESIGN, d.name))


class ScoreEntry(BaseModel):
    distance_m: float
    time_s: float
    achieved_at: datetime


class _ScoreFile(BaseModel):
    schema_version: int = SCORES_SCHEMA_VERSION
    best: dict[str, ScoreEntry] = Field(default_factory=dict)


class ScoreRepository:
    """Best distance per (design name, terrain seed), stored in one JSON file.

    A file that cannot be read never stops the game: it is moved aside, not deleted, and the
    scores start empty. :attr:`notice` then says so in words for the player."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self.notice: str | None = None
        self._writable = True
        """False when an unreadable file could not be moved: never write over it."""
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
        except (OSError, ValueError) as exc:  # ValueError: bad JSON, bad content or bad UTF-8
            log.warning("cannot load scores %s: %s", self._path, exc)
            return self._start_over("Your best scores could not be read")
        if data.schema_version > SCORES_SCHEMA_VERSION:
            return self._start_over("Your best scores are from a newer version")
        return data

    def _start_over(self, problem: str) -> _ScoreFile:
        """Move the file to the first free ``scores.json.bad``, ``.bad2``... and start empty."""
        n = 1
        while (
            aside := self._path.with_name(f"{self._path.name}.bad{n if n > 1 else ''}")
        ).exists():
            n += 1
        try:
            self._path.rename(aside)
        except OSError as exc:
            log.warning("cannot move %s aside: %s", self._path, exc)
            self._writable = False
            self.notice = f"{problem}. New ones won't be saved."
        else:
            self.notice = f"{problem}. Starting fresh; the old file is now {aside.name}."
        return _ScoreFile()

    def _write(self) -> None:
        if not self._writable:
            return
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
        except OSError, ValueError:
            return Profile()  # a broken profile is not worth refusing to start over
