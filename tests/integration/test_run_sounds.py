"""RunSounds turns session events into the right sounds (with a recording stand-in for Audio)."""

from dataclasses import replace

from tests.factories import make_buggy
from tests.integration.sim import FLAT
from torque.config import AudioConfig, Config
from torque.domain.parts import DEFAULT_CATALOG
from torque.game.audio.mixer import Audio
from torque.game.audio.run_sounds import RunSounds
from torque.physics.session import RunSession

CFG = Config(terrain=FLAT)


class Recorder(Audio):
    def __init__(self) -> None:
        self.config = AudioConfig()
        self.muted = False
        self.available = False
        self.played: list[str] = []
        self.loops: dict[str, float] = {}
        self._sounds = {}
        self._loops = {}
        self._levels = {}

    def play(self, name: str, volume: float = 1.0) -> None:
        self.played.append(name)

    def set_loop(self, name: str, level: float) -> None:
        self.loops[name] = level

    def stop_loops(self) -> None:
        self.loops = dict.fromkeys(self.loops, 0.0)


def _drive(session: RunSession, sounds: RunSounds, seconds: float) -> None:
    for _ in range(round(seconds * 60)):
        for _ in range(2):
            session.step()
        sounds.update(1 / 60)


def test_engine_runs_while_driving_and_stops_at_the_end() -> None:
    audio = Recorder()
    session = RunSession(make_buggy(), 1, CFG)
    sounds = RunSounds(audio, session)
    assert audio.played == ["start"]
    _drive(session, sounds, 2.0)
    engine = sum(v for k, v in audio.loops.items() if k.startswith("engine"))
    assert engine > 0.3
    assert audio.loops.get("thrust", 0.0) == 0.0
    session.abort()
    sounds.update(1 / 60)
    assert all(v == 0.0 for v in audio.loops.values())


def test_thrust_loop_follows_the_key() -> None:
    audio = Recorder()
    design = make_buggy()
    design.add_thruster(design.links[0].id, design.links[0].b)
    session = RunSession(design, 1, CFG)
    sounds = RunSounds(audio, session)
    session.set_thrust(True)
    _drive(session, sounds, 0.5)
    assert audio.loops["thrust"] > 0.5
    session.set_thrust(False)
    _drive(session, sounds, 1.0)
    assert audio.loops["thrust"] == 0.0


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
    assert Audio.toggle_mute(audio) is False
