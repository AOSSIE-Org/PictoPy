import os
from pathlib import Path
from typing import Set

import pytest

from app.utils import folder_presence


@pytest.fixture(autouse=True)
def volumes_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    path = tmp_path / "folder_volumes.json"
    monkeypatch.setattr(folder_presence, "FOLDER_VOLUMES_PATH", str(path))
    return path


@pytest.fixture
def mounted(monkeypatch: pytest.MonkeyPatch) -> Set[str]:
    """Paths reported as mount points, on top of the real ones."""
    paths: Set[str] = set()
    real_ismount = os.path.ismount
    monkeypatch.setattr(
        os.path, "ismount", lambda p: str(p) in paths or real_ismount(p)
    )
    return paths


def test_present_folder_is_not_deleted(tmp_path: Path) -> None:
    assert folder_presence.folder_util_is_deleted(str(tmp_path)) is False


def test_removed_folder_is_deleted(tmp_path: Path) -> None:
    folder = tmp_path / "photos"
    folder.mkdir()
    folder_presence.folder_util_record_volumes([str(folder)])
    folder.rmdir()

    assert folder_presence.folder_util_find_deleted([str(folder)]) == [str(folder)]


def test_folder_with_missing_parent_is_not_deleted(tmp_path: Path) -> None:
    missing = tmp_path / "unplugged" / "photos"

    assert folder_presence.folder_util_is_deleted(str(missing)) is False


@pytest.mark.parametrize("error", [PermissionError(13, "denied"), OSError(5, "I/O")])
def test_unreadable_folder_is_not_deleted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, error: OSError
) -> None:
    def fail(_: str) -> None:
        raise error

    monkeypatch.setattr(folder_presence.os, "lstat", fail)

    assert folder_presence.folder_util_is_deleted(str(tmp_path / "photos")) is False


def test_folder_on_unmounted_volume_is_not_deleted(
    tmp_path: Path, mounted: Set[str]
) -> None:
    drive = tmp_path / "drive"
    folder = drive / "photos"
    folder.mkdir(parents=True)
    mounted.add(os.path.realpath(drive))
    folder_presence.folder_util_record_volumes([str(folder)])

    # Unmounting hides the contents but leaves the empty mount point behind.
    mounted.clear()
    folder.rmdir()
    assert folder_presence.folder_util_is_deleted(str(folder)) is False

    # Recording again must not mistake the parent volume for the real one.
    folder_presence.folder_util_record_volumes([str(folder)])
    assert folder_presence.folder_util_is_deleted(str(folder)) is False

    mounted.add(os.path.realpath(drive))
    assert folder_presence.folder_util_is_deleted(str(folder)) is True


def test_unmounted_mount_point_keeps_its_recorded_volume(
    tmp_path: Path, mounted: Set[str]
) -> None:
    drive = tmp_path / "drive"
    drive.mkdir()
    mounted.add(os.path.realpath(drive))
    folder_presence.folder_util_record_volumes([str(drive)])

    # The tracked folder is the mount point: first left empty, then removed.
    mounted.clear()
    folder_presence.folder_util_record_volumes([str(drive)])
    drive.rmdir()

    assert folder_presence.folder_util_is_deleted(str(drive)) is False


@pytest.mark.parametrize("path_names_volume", [True, False])
def test_unrecorded_folder_needs_a_path_that_names_its_volume(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, path_names_volume: bool
) -> None:
    monkeypatch.setattr(folder_presence, "PATHS_NAME_THEIR_VOLUME", path_names_volume)

    deleted = folder_presence.folder_util_is_deleted(str(tmp_path / "gone"))

    assert deleted is path_names_volume


def test_unreadable_volumes_file_is_ignored(tmp_path: Path, volumes_file: Path) -> None:
    volumes_file.write_text("not json", encoding="utf-8")

    folder_presence.folder_util_record_volumes([str(tmp_path)])

    assert str(tmp_path) in folder_presence._load_volumes()


def test_folders_no_longer_in_library_are_forgotten(tmp_path: Path) -> None:
    folder_presence.folder_util_record_volumes([str(tmp_path)])
    folder_presence.folder_util_record_volumes([])

    assert folder_presence._load_volumes() == {}
