"""Scene contract and the shared context handed to every scene."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

import pygame

from torque.config import Config
from torque.domain.design import VehicleDesign
from torque.domain.parts import Catalog
from torque.domain.persistence import DesignRepository, ProfileRepository, ScoreRepository
from torque.domain.settings import SettingsRepository
from torque.domain.sharing import Challenge
from torque.game.audio.mixer import Audio
from torque.game.keymap import Keymap
from torque.game.render.canvas import Canvas
from torque.game.ui.settings_panel import SettingsPanel
from torque.game.ui.theme import Fonts


@dataclass
class RunPrefs:
    """Run-scene choices that last for the session (not saved)."""

    speed: int = 1
    """Simulation speed multiplier: the same fixed steps, more of them per frame."""


@dataclass(frozen=True)
class GameContext:
    config: Config
    catalog: Catalog
    fonts: Fonts
    designs: DesignRepository
    scores: ScoreRepository
    builtin_designs: tuple[VehicleDesign, ...]
    audio: Audio
    profile: ProfileRepository
    settings: SettingsRepository
    keymap: Keymap
    prefs: RunPrefs = field(default_factory=RunPrefs)


class Navigator(Protocol):
    def open_build(self) -> None: ...

    def open_run(
        self, design: VehicleDesign, seed: int, challenge: Challenge | None = None
    ) -> None: ...

    def quit(self) -> None: ...


class Scene(ABC):
    def __init__(self, ctx: GameContext, nav: Navigator) -> None:
        self.ctx = ctx
        self.nav = nav

    def on_enter(self) -> None:  # noqa: B027 - optional hook
        """Called whenever the scene becomes active."""

    def resize(self, size: tuple[int, int]) -> None:  # noqa: B027 - optional hook
        """Lay the scene out again for a window of ``size`` pixels."""

    def toggle_sound(self) -> bool:
        """Switch sound on or off, for next time too. Returns True if it is now on."""
        on = self.ctx.audio.toggle_mute()
        self.ctx.settings.update(muted=not on)
        return on

    def settings_panel(
        self, size: tuple[int, int], on_change: Callable[[], None], on_close: Callable[[], None]
    ) -> SettingsPanel:
        ctx = self.ctx
        return SettingsPanel(
            ctx.audio, ctx.keymap, ctx.settings, size=size, on_change=on_change, on_close=on_close
        )

    @abstractmethod
    def handle_event(self, event: pygame.event.Event) -> None: ...

    def confirm_quit(self) -> None:
        """The window is being closed with unsaved work: ask first, or just quit."""
        self.nav.quit()

    @abstractmethod
    def update(self, dt: float) -> None: ...

    @abstractmethod
    def draw(self, canvas: Canvas) -> None: ...
