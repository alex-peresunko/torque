"""The player's settings (sound and keys), stored in one JSON file."""

from __future__ import annotations

import logging
from pathlib import Path

from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

SETTINGS_SCHEMA_VERSION = 1


class Settings(BaseModel):
    schema_version: int = SETTINGS_SCHEMA_VERSION
    volume: float | None = Field(default=None, ge=0.0, le=1.0)
    """Master volume; None until the player changes it."""
    muted: bool = False
    keys: dict[str, str] = Field(default_factory=dict)
    """Shortcuts the player changed: binding id to key name."""


class SettingsRepository:
    """Loads the settings once and saves every change. Settings are never worth stopping the
    game for: an unreadable file means defaults, and a failed save is only logged."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self.settings = self._read()

    def update(
        self,
        *,
        volume: float | None = None,
        muted: bool | None = None,
        keys: dict[str, str] | None = None,
    ) -> bool:
        """Change what is given and save. Returns whether it reached the disk."""
        given = {"volume": volume, "muted": muted, "keys": keys}
        changes = {name: value for name, value in given.items() if value is not None}
        self.settings = self.settings.model_copy(update=changes)
        tmp = self._path.with_suffix(".json.tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(self.settings.model_dump_json(indent=2), encoding="utf-8")
            tmp.replace(self._path)
        except OSError as exc:
            log.warning("cannot save settings %s: %s", self._path, exc)
            return False
        return True

    def _read(self) -> Settings:
        if not self._path.exists():
            return Settings()
        try:
            return Settings.model_validate_json(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:  # ValueError: bad JSON, bad content or bad UTF-8
            log.warning("cannot load settings %s: %s", self._path, exc)
            return Settings()
