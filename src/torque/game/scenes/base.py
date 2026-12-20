"""Scene contract and the shared context handed to every scene."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Protocol

import pygame

from torque.config import Config
from torque.domain.design import VehicleDesign
from torque.domain.parts import Catalog
from torque.domain.persistence import DesignRepository, ProfileRepository, ScoreRepository
from torque.domain.sharing import Challenge
from torque.game.audio.mixer import Audio
from torque.game.render.canvas import Canvas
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

    @abstractmethod
    def handle_event(self, event: pygame.event.Event) -> None: ...

    def confirm_quit(self) -> None:
        """The window is being closed with unsaved work: ask first, or just quit."""
        self.nav.quit()

    @abstractmethod
    def update(self, dt: float) -> None: ...

    @abstractmethod
    def draw(self, canvas: Canvas) -> None: ...
