from pathlib import Path

import pytest

from torque.domain.settings import Settings, SettingsRepository


def test_changes_are_kept(tmp_path: Path) -> None:
    path = tmp_path / "home" / "settings.json"
    repo = SettingsRepository(path)
    assert repo.settings == Settings()
    assert repo.update(volume=0.25)
    assert repo.update(muted=True)
    assert repo.update(keys={"run.rocket": "X"})
    again = SettingsRepository(path).settings
    assert (again.volume, again.muted, again.keys) == (0.25, True, {"run.rocket": "X"})
    repo.update(muted=False, keys={})  # false and empty are changes too
    again = SettingsRepository(path).settings
    assert (again.volume, again.muted, again.keys) == (0.25, False, {})


@pytest.mark.parametrize("content", [b"{oops", b"\xff\xfe", b'{"volume": 7}'])
def test_a_broken_file_means_defaults(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "settings.json"
    path.write_bytes(content)
    assert SettingsRepository(path).settings == Settings()


def test_a_failed_save_is_reported_not_raised(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("")
    repo = SettingsRepository(blocker / "settings.json")
    assert not repo.update(muted=True)
    assert repo.settings.muted
