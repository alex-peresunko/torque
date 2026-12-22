"""Share codes: a vehicle or a run as one line of text that survives any chat app.

A code is a prefix naming its kind and format version, then URL-safe base64 of
zlib-compressed JSON. ``TQV1:`` holds a vehicle design, ``TQC1:`` a challenge: a design,
the track seed, the result and the input log that reproduces it.
"""

from __future__ import annotations

import base64
import binascii
import re
import zlib
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from torque.domain.design import VehicleDesign
from torque.domain.inputs import InputEvent
from torque.domain.persistence import NICKNAME_MAX

VEHICLE_PREFIX = "TQV1:"
CHALLENGE_PREFIX = "TQC1:"
MAX_CODE_CHARS = 200_000
MAX_JSON_BYTES = 256 * 1024
"""Decompressed size cap, so a crafted code cannot exhaust memory."""

PHYSICS_VERSION = 3
"""Bump whenever a change makes old runs replay differently: physics code, part numbers,
terrain or rules. ``tests/integration/test_physics_version.py`` fails until you do."""
_PHYSICS_TAG = re.compile(r"\+physics\.(\d+)$")


def version_tag(game_version: str) -> str:
    """What a challenge records as its ``game_version``: ``0.1.0+physics.3``. It lives in that
    text, not a field of its own, because older copies of the game refuse unknown fields."""
    return f"{game_version}+physics.{PHYSICS_VERSION}"


class SharingError(ValueError):
    """A share code could not be read."""


class Challenge(BaseModel):
    """A finished run that someone else can verify, race as a ghost, or try to beat."""

    model_config = ConfigDict(extra="forbid")

    design: VehicleDesign
    seed: int = Field(ge=1)
    nickname: str = Field(default="", max_length=NICKNAME_MAX)
    distance_m: float = Field(ge=0.0)
    time_s: float = Field(ge=0.0)
    inputs: list[InputEvent] = Field(default_factory=list)
    game_version: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def same_physics(self) -> bool:
        """Whether it was driven under this version's physics, so it should replay exactly.
        Codes from before physics versions count as different."""
        tag = _PHYSICS_TAG.search(self.game_version)
        return tag is not None and int(tag[1]) == PHYSICS_VERSION


def encode_design(design: VehicleDesign) -> str:
    return VEHICLE_PREFIX + _pack(design.model_dump_json())


def decode_design(code: str) -> VehicleDesign:
    text = _unpack(code, VEHICLE_PREFIX)
    try:
        return VehicleDesign.model_validate_json(text)
    except ValidationError as exc:
        raise SharingError(f"not a valid vehicle: {_first_error(exc)}") from exc


def encode_challenge(challenge: Challenge) -> str:
    return CHALLENGE_PREFIX + _pack(challenge.model_dump_json())


def decode_challenge(code: str) -> Challenge:
    text = _unpack(code, CHALLENGE_PREFIX)
    try:
        return Challenge.model_validate_json(text)
    except ValidationError as exc:
        raise SharingError(f"not a valid challenge: {_first_error(exc)}") from exc


def decode_any(code: str) -> VehicleDesign | Challenge:
    """Decode a vehicle or a challenge code, whichever ``code`` is."""
    stripped = code.strip()
    if stripped.startswith(CHALLENGE_PREFIX):
        return decode_challenge(stripped)
    if stripped.startswith(VEHICLE_PREFIX):
        return decode_design(stripped)
    raise SharingError(
        f"not a Torque code (vehicles start with {VEHICLE_PREFIX}, challenges with "
        f"{CHALLENGE_PREFIX})"
    )


def _pack(text: str) -> str:
    raw = zlib.compress(text.encode("utf-8"), level=9)
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unpack(code: str, prefix: str) -> str:
    code = "".join(code.split())  # chat apps like to wrap long lines
    if not code.startswith(prefix):
        kind = "vehicle" if prefix == VEHICLE_PREFIX else "challenge"
        raise SharingError(f"not a Torque {kind} code (it should start with {prefix})")
    body = code[len(prefix) :]
    if len(body) > MAX_CODE_CHARS:
        raise SharingError("code is too long")
    try:
        raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        inflater = zlib.decompressobj()
        data = inflater.decompress(raw, MAX_JSON_BYTES)
        if inflater.unconsumed_tail:
            raise SharingError("code is too large")
        if not inflater.eof:
            raise SharingError("code is cut short")
        return data.decode("utf-8")
    except (binascii.Error, zlib.error, UnicodeDecodeError, ValueError) as exc:
        if isinstance(exc, SharingError):
            raise
        raise SharingError("code is damaged (was it copied completely?)") from exc


def _first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    where = ".".join(str(p) for p in err["loc"])
    return f"{where}: {err['msg']}" if where else str(err["msg"])
