import json
import os
from pathlib import Path
from typing import Dict, List, Optional

import pytest

from app.utils import folder_presence


@pytest.fixture(autouse=True)
def volumes_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    path = tmp_path / "folder_volumes.json"
    monkeypatch.setattr(folder_presence, "FOLDER_VOLUMES_PATH", str(path))
    return path


@pytest.fixture
def mounted(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Optional[str]]:
    """Volume IDs by mount point, on top of the real mounts."""
    volumes: Dict[str, Optional[str]] = {}
    real_ismount = os.path.ismount
    real_read = folder_presence._read_volume_id
    monkeypatch.setattr(
        os.path, "ismount", lambda p: str(p) in volumes or real_ismount(p)
    )
    monkeypatch.setattr(
        folder_presence,
        "_read_volume_id",
        lambda root: volumes[root] if root in volumes else real_read(root),
    )
    return volumes


def _find_deleted(*folders: Path) -> List[str]:
    return folder_presence.folder_util_find_deleted([str(f) for f in folders])


def _record(*folders: Path) -> None:
    folder_presence.folder_util_record_volumes([str(f) for f in folders])


def test_only_removed_folder_is_deleted(tmp_path: Path) -> None:
    removed, present = tmp_path / "removed", tmp_path / "present"
    removed.mkdir()
    present.mkdir()
    _record(removed, present)
    removed.rmdir()

    assert _find_deleted(removed, present) == [str(removed)]


@pytest.mark.parametrize("recorded", [True, False])
def test_missing_parent_is_only_trusted_for_recorded_folders(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, recorded: bool
) -> None:
    monkeypatch.setattr(folder_presence, "_is_on_windows_system_drive", lambda _: True)
    folder = tmp_path / "parent" / "photos"
    folder.mkdir(parents=True)
    if recorded:
        _record(folder)
    folder.rmdir()
    folder.parent.rmdir()

    assert _find_deleted(folder) == ([str(folder)] if recorded else [])


@pytest.mark.parametrize("error", [PermissionError(13, "denied"), OSError(5, "I/O")])
def test_unreadable_folder_is_not_deleted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, error: OSError
) -> None:
    folder = tmp_path / "photos"
    folder.mkdir()
    _record(folder)

    def fail(_: str) -> None:
        raise error

    monkeypatch.setattr(folder_presence.os, "lstat", fail)

    assert _find_deleted(folder) == []


@pytest.mark.parametrize("other_volume", [None, "disk-b"], ids=["unmounted", "swapped"])
def test_folder_is_kept_until_its_own_volume_is_back(
    tmp_path: Path, mounted: Dict[str, Optional[str]], other_volume: Optional[str]
) -> None:
    drive = tmp_path / "drive"
    folder = drive / "photos"
    folder.mkdir(parents=True)
    root = os.path.realpath(drive)
    mounted[root] = "disk-a"
    _record(folder)

    # The mount point stays behind, empty or taken over by another disk.
    del mounted[root]
    if other_volume:
        mounted[root] = other_volume
    folder.rmdir()
    assert _find_deleted(folder) == []

    # A folder of the same name there must not replace the record.
    folder.mkdir()
    _record(folder)
    folder.rmdir()
    assert _find_deleted(folder) == []

    mounted[root] = "disk-a"
    assert _find_deleted(folder) == [str(folder)]


def test_unmounted_mount_point_is_not_deleted(
    tmp_path: Path, mounted: Dict[str, Optional[str]]
) -> None:
    drive = tmp_path / "drive"
    drive.mkdir()
    mounted[os.path.realpath(drive)] = "disk-a"
    _record(drive)

    # The tracked folder is the mount point: first left empty, then removed.
    mounted.clear()
    _record(drive)
    drive.rmdir()

    assert _find_deleted(drive) == []


def test_parent_is_kept_while_a_subfolder_is_on_a_missing_volume(
    tmp_path: Path, mounted: Dict[str, Optional[str]]
) -> None:
    library = tmp_path / "library"
    local, external = library / "local", library / "external"
    local.mkdir(parents=True)
    external.mkdir()
    root = os.path.realpath(external)
    mounted[root] = "disk-a"
    _record(library, local, external)

    del mounted[root]
    local.rmdir()
    external.rmdir()
    # A subfolder that is certainly deleted can still go on its own.
    assert _find_deleted(library, local, external) == [str(local)]
    library.rmdir()

    # Removing the parent would cascade to the external disk's photos.
    assert _find_deleted(library, local, external) == [str(local)]
    assert _find_deleted(library, local) == [str(library)]


@pytest.mark.parametrize("on_system_drive", [True, False])
def test_unrecorded_folder_is_deleted_only_on_the_system_drive(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, on_system_drive: bool
) -> None:
    monkeypatch.setattr(
        folder_presence, "_is_on_windows_system_drive", lambda _: on_system_drive
    )
    folder = tmp_path / "gone"

    assert _find_deleted(folder) == ([str(folder)] if on_system_drive else [])


def test_volume_that_cannot_be_identified_is_not_recorded(
    tmp_path: Path, mounted: Dict[str, Optional[str]], volumes_file: Path
) -> None:
    mounted[os.path.realpath(tmp_path)] = None

    _record(tmp_path)

    assert not volumes_file.exists()


def test_this_system_can_identify_the_volume_of_a_folder(tmp_path: Path) -> None:
    root = folder_presence._find_volume_root(str(tmp_path))

    volume_id = folder_presence._read_volume_id(root)

    assert volume_id
    assert volume_id == folder_presence._read_volume_id(root)
    assert folder_presence._read_volume_id(str(tmp_path / "missing")) is None


@pytest.mark.parametrize("content", ["not json", "[]", '{"/photos": "/"}'])
def test_unreadable_volumes_file_is_ignored(
    tmp_path: Path, volumes_file: Path, content: str
) -> None:
    volumes_file.write_text(content, encoding="utf-8")

    _record(tmp_path)

    assert list(json.loads(volumes_file.read_text(encoding="utf-8"))) == [str(tmp_path)]


def test_saving_is_retried_while_another_program_reads_the_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    real_replace = os.replace
    failures = [PermissionError(13, "in use")] * 2

    def replace(source: str, destination: str) -> None:
        if failures:
            raise failures.pop()
        real_replace(source, destination)

    monkeypatch.setattr(folder_presence.os, "replace", replace)

    _record(tmp_path)

    assert list(folder_presence._load_volumes()) == [str(tmp_path)]


def test_folders_no_longer_in_library_are_forgotten(tmp_path: Path) -> None:
    _record(tmp_path)
    _record()

    assert folder_presence._load_volumes() == {}
