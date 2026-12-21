from pathlib import Path

import pytest

from tests.factories import make_buggy
from torque.config import GameRules
from torque.domain.persistence import (
    DesignRepository,
    PersistenceError,
    ProfileRepository,
    ScoreRepository,
    clean_nickname,
    default_data_dir,
    load_builtin_designs,
    load_design_file,
    safe_name,
)
from torque.domain.validation import has_errors, validate


def test_design_round_trip(tmp_path: Path) -> None:
    repo = DesignRepository(tmp_path)
    design = make_buggy(name="My Buggy!")
    path = repo.save(design)
    assert path.name == "My_Buggy.json"
    assert repo.list_names() == ["My_Buggy"]
    assert repo.load("My Buggy!") == design
    repo.delete("My Buggy!")
    assert repo.list_names() == []


def test_list_names_on_missing_dir(tmp_path: Path) -> None:
    assert DesignRepository(tmp_path / "nope").list_names() == []


def test_corrupt_design_raises(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(PersistenceError):
        load_design_file(bad)


def test_builtin_designs_load_and_are_valid() -> None:
    designs = load_builtin_designs()
    assert len(designs) >= 4
    assert designs[0].name == "starter_buggy"  # the game opens with it
    for design in designs:
        assert not has_errors(validate(design, GameRules())), design.name


def test_scores_keep_only_best_and_persist(tmp_path: Path) -> None:
    path = tmp_path / "scores.json"
    scores = ScoreRepository(path)
    assert scores.record("buggy", 7, 50.0, 10.0) is True
    assert scores.record("buggy", 7, 40.0, 10.0) is False
    assert scores.record("buggy", 8, 10.0, 3.0) is True
    reloaded = ScoreRepository(path)
    best = reloaded.best("buggy", 7)
    assert best is not None and best.distance_m == 50.0
    assert reloaded.best("other", 7) is None


@pytest.mark.parametrize(
    "content", [b"[]", b"{broken", b"\xff\xfe", b'{"schema_version": 99, "best": {}}']
)
def test_unreadable_scores_are_set_aside(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "scores.json"
    for aside in ("scores.json.bad", "scores.json.bad2"):  # an earlier one is never replaced
        path.write_bytes(content)
        scores = ScoreRepository(path)
        assert scores.notice is not None and aside in scores.notice
        assert (tmp_path / aside).read_bytes() == content
        assert scores.best("buggy", 7) is None
    scores.record("buggy", 7, 50.0, 10.0)
    reloaded = ScoreRepository(path)
    assert reloaded.notice is None
    assert reloaded.best("buggy", 7) is not None


def test_scores_that_cannot_be_moved_are_not_written_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "scores.json"
    path.write_text("{broken")

    def refuse(self: Path, target: Path) -> Path:
        raise PermissionError

    monkeypatch.setattr(Path, "rename", refuse)
    scores = ScoreRepository(path)
    assert scores.notice is not None
    assert scores.record("buggy", 7, 50.0, 10.0)  # still counts for this session
    assert path.read_text() == "{broken"


def test_safe_name_and_data_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert safe_name("  ../evil name ") == "evil_name"
    assert safe_name("///") == "untitled"
    assert safe_name("con") == "con_"  # reserved device names fail on Windows
    assert safe_name("COM1") == "COM1_"
    assert safe_name("console") == "console"
    monkeypatch.setenv("TORQUE_HOME", str(tmp_path))
    assert default_data_dir() == tmp_path
    monkeypatch.delenv("TORQUE_HOME")
    assert default_data_dir().name == ".torque"


def test_profile_is_created_once_and_keeps_its_nickname(tmp_path: Path) -> None:
    path = tmp_path / "profile.json"
    first = ProfileRepository(path)
    assert first.profile.nickname == ""
    assert first.set_nickname("  Alice  the <b>Great</b>!! ") == "Alice the bGreatb"
    again = ProfileRepository(path)
    assert again.profile == first.profile


def test_nickname_is_trimmed_to_length() -> None:
    assert len(clean_nickname("x" * 100)) == 24
    assert clean_nickname("   ") == ""


def test_broken_profile_starts_fresh(tmp_path: Path) -> None:
    path = tmp_path / "profile.json"
    path.write_text("{oops", encoding="utf-8")
    assert ProfileRepository(path).profile.nickname == ""
