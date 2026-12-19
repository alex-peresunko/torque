"""Player inputs during a run, stamped with the physics step they apply before.

A run is fully decided by the design, the terrain seed and this log (the physics runs at a
fixed step), so the log is what makes a run shareable: it can be replayed to check a
claimed distance or drawn as a ghost.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class InputKind(StrEnum):
    THROTTLE_MODE = "mode"
    """Toggle between auto and manual throttle (value unused)."""
    THROTTLE = "throttle"
    """Manual throttle, -1..1."""
    IGNITE = "ignite"
    """Light the next unused rocket (value unused)."""
    THRUST = "thrust"
    """Old runs: thrust key down (1) or up (0); key down lights the next rocket."""
    ACTUATORS = "actuators"
    """Toggle pistons and hinges (value unused)."""
    ABORT = "abort"
    """End the run (value unused)."""


class InputEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    step: int = Field(ge=0)
    """Number of physics steps completed when the input was given."""
    kind: InputKind
    value: float = Field(default=0.0, ge=-1.0, le=1.0)
