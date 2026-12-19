"""RunSounds turns session events into the right sounds (with a recording stand-in for Audio)."""

from dataclasses import replace

import numpy as np

from tests.factories import make_buggy
from tests.integration.sim import FLAT
from torque.config import AudioConfig, Config
from torque.domain.parts import DEFAULT_CATALOG
from torque.game.audio.engine import IDLE_RPM
from torque.game.audio.mixer import CHUNK, Audio, Render
from torque.game.audio.run_sounds import SLAM_NS, RunSounds
from torque.physics.session import RunSession

CFG = Config(terrain=FLAT)


class Recorder(Audio):
    def __init__(self) -> None:
        self.config = AudioConfig()
        self.muted = False
        self.available = False
        self.played: list[str] = []
        self.loops: dict[str, float] = {}
        self.streamed: dict[str, int] = {}
        self._format = (22_050, 1)
        self._sounds = {}
        self._loops = {}
        self._levels = {}
        self._streams = {}
        self._stream_levels = {}
        self._runs_out = {}

    def play(self, name: str, volume: float = 1.0) -> None:
        self.played.append(name)

    def set_loop(self, name: str, level: float) -> None:
        self.loops[name] = level

    def stream(self, name: str, render: Render, level: float) -> None:
        if level > 0.0:
            render(CHUNK)
            self.streamed[name] = self.streamed.get(name, 0) + 1

    def stop_loops(self) -> None:
        self.loops = dict.fromkeys(self.loops, 0.0)
        self.streamed.clear()


def _drive(session: RunSession, sounds: RunSounds, seconds: float) -> None:
    for _ in range(round(seconds * 60)):
        for _ in range(2):
            session.step()
        sounds.update(1 / 60)


def test_engine_cranks_runs_while_driving_and_stops_at_the_end() -> None:
    audio = Recorder()
    session = RunSession(make_buggy(), 1, CFG)
    sounds = RunSounds(audio, session)
    assert audio.played == []  # no canned cue: the engine itself starts
    assert sounds.engine is not None and not sounds.engine.running
    _drive(session, sounds, 2.0)
    assert audio.streamed["engine"] == 120  # once a frame
    assert sounds.engine.running
    assert sounds.engine.rpm > 1.3 * IDLE_RPM  # revving with the wheels
    assert audio.loops.get("thrust", 0.0) == 0.0
    session.abort()
    sounds.update(1 / 60)
    assert audio.streamed == {}
    assert all(v == 0.0 for v in audio.loops.values())


def test_a_vehicle_without_motors_has_no_engine() -> None:
    audio = Recorder()
    sounds = RunSounds(audio, RunSession(make_buggy(motors=False), 1, CFG))
    assert sounds.engine is None
    assert audio.played == ["start"]


def test_thrust_loop_plays_while_a_rocket_burns_and_it_fizzles_out() -> None:
    audio = Recorder()
    design = make_buggy()
    design.add_thruster(design.links[0].id, design.links[0].b)
    session = RunSession(design, 1, CFG)
    sounds = RunSounds(audio, session)
    session.ignite()
    _drive(session, sounds, 0.5)
    assert audio.loops["thrust"] > 0.5
    _drive(session, sounds, DEFAULT_CATALOG.thruster.burn_s)
    assert audio.loops["thrust"] == 0.0
    assert "fizzle" in audio.played


def test_breaking_snaps_and_crashing_ends_with_a_crash() -> None:
    audio = Recorder()
    weak = replace(DEFAULT_CATALOG, joints=replace(DEFAULT_CATALOG.joints, beam_n=20.0))
    session = RunSession(make_buggy(), 1, CFG, weak)
    sounds = RunSounds(audio, session)
    _drive(session, sounds, 6.0)
    assert "snap" in audio.played
    assert session.is_over
    assert audio.played[-1] in {"crash", "stuck", "power_down"}


def test_new_best_fanfare_is_delayed() -> None:
    audio = Recorder()
    session = RunSession(make_buggy(), 1, CFG)
    sounds = RunSounds(audio, session)
    session.abort()
    sounds.update(1 / 60)
    sounds.new_best()
    sounds.update(0.1)
    assert "fanfare" not in audio.played
    sounds.update(0.5)
    assert audio.played[-1] == "fanfare"


def test_audio_without_a_device_is_silent_but_safe() -> None:
    audio = Recorder()
    Audio.play(audio, "snap")  # the real implementation with no sounds loaded
    Audio.set_loop(audio, "thrust", 1.0)
    Audio.stream(audio, "engine", np.zeros, 1.0)
    assert Audio.toggle_mute(audio) is False


def _impact(strength: float) -> tuple[Recorder, RunSounds]:
    audio = Recorder()
    session = RunSession(make_buggy(motors=False), 1, CFG)
    sounds = RunSounds(audio, session)
    audio.played.clear()
    session.impacts.append(strength)
    sounds.update(1 / 60)
    return audio, sounds


def test_a_hard_landing_slams_and_a_soft_one_only_thuds() -> None:
    audio, sounds = _impact(SLAM_NS + 10.0)
    assert audio.played == ["thud", "slam"]
    assert sounds.last_impact == SLAM_NS + 10.0
    audio, _ = _impact(SLAM_NS - 20.0)
    assert audio.played == ["thud"]
