import base64
import zlib

import pytest

from tests.factories import make_buggy
from torque.domain.inputs import InputEvent, InputKind
from torque.domain.sharing import (
    CHALLENGE_PREFIX,
    PHYSICS_VERSION,
    VEHICLE_PREFIX,
    Challenge,
    SharingError,
    decode_any,
    decode_challenge,
    decode_design,
    encode_challenge,
    encode_design,
    version_tag,
)


def _challenge() -> Challenge:
    return Challenge(
        design=make_buggy(),
        seed=77,
        nickname="alice",
        distance_m=312.5,
        time_s=41.0,
        inputs=[
            InputEvent(step=0, kind=InputKind.THROTTLE_MODE),
            InputEvent(step=12, kind=InputKind.THROTTLE, value=1.0),
            InputEvent(step=400, kind=InputKind.THRUST, value=1.0),
        ],
        game_version="0.1.0",
    )


def test_vehicle_code_round_trips() -> None:
    design = make_buggy()
    code = encode_design(design)
    assert code.startswith(VEHICLE_PREFIX)
    assert code.isascii()
    assert decode_design(code) == design


def test_vehicle_code_is_compact() -> None:
    assert len(encode_design(make_buggy())) < len(make_buggy().model_dump_json()) / 2


def test_challenge_code_round_trips() -> None:
    challenge = _challenge()
    code = encode_challenge(challenge)
    assert code.startswith(CHALLENGE_PREFIX)
    assert decode_challenge(code) == challenge
    assert decode_any(code) == challenge


def test_challenges_know_which_physics_they_were_driven_under() -> None:
    challenge = _challenge()
    assert not challenge.same_physics  # from before physics versions
    now = challenge.model_copy(update={"game_version": version_tag("0.1.0")})
    assert decode_challenge(encode_challenge(now)).same_physics
    other = f"0.1.0+physics.{PHYSICS_VERSION + 1}"
    assert not challenge.model_copy(update={"game_version": other}).same_physics


def test_codes_survive_line_wrapping_and_whitespace() -> None:
    code = encode_design(make_buggy())
    wrapped = "  " + "\n".join(code[i : i + 40] for i in range(0, len(code), 40)) + "\n"
    assert decode_any(wrapped) == make_buggy()


def test_wrong_prefix_is_rejected() -> None:
    with pytest.raises(SharingError, match="TQV1"):
        decode_design("hello")
    with pytest.raises(SharingError, match="TQC1"):
        decode_challenge(encode_design(make_buggy()))


def test_damaged_code_is_rejected() -> None:
    code = encode_design(make_buggy())
    with pytest.raises(SharingError, match=r"damaged|cut short"):
        decode_design(code[: len(code) // 2])
    with pytest.raises(SharingError, match="damaged"):
        decode_design(VEHICLE_PREFIX + "!!!not-base64!!!")


def test_oversized_payload_is_rejected() -> None:
    bomb = zlib.compress(b" " * (2 * 1024 * 1024), level=9)
    code = VEHICLE_PREFIX + base64.urlsafe_b64encode(bomb).decode().rstrip("=")
    with pytest.raises(SharingError, match="too large"):
        decode_design(code)


def test_invalid_content_is_rejected() -> None:
    raw = zlib.compress(b'{"nodes": 5}')
    code = VEHICLE_PREFIX + base64.urlsafe_b64encode(raw).decode()
    with pytest.raises(SharingError, match="not a valid vehicle"):
        decode_design(code)
