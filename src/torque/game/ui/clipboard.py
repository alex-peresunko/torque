"""System clipboard access that degrades to "unavailable" instead of raising."""

from __future__ import annotations

import pygame


def copy_text(text: str) -> bool:
    try:
        pygame.scrap.put_text(text)
    except pygame.error:
        return False
    return True


def paste_text() -> str | None:
    try:
        text = pygame.scrap.get_text()
    except pygame.error:
        return None
    return text or None
