import logging
import os
import shutil
import time
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Tuple

import pytest
from watchfiles import Change

from app.utils import watcher

FolderIdPath = Tuple[str, str]


def _wait_for(condition: Callable[[], bool], timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return condition()


class FakeBackend:
    """Stands in for the folders table and the backend's folder endpoints."""

    def __init__(self, folders: List[FolderIdPath]) -> None:
        self.folders = list(folders)
        self.deleted: List[List[str]] = []
        self.synced: List[FolderIdPath] = []

    def get_all_folders(self) -> List[FolderIdPath]:
        return list(self.folders)

    def delete_folders(self, folder_ids: List[str]) -> bool:
        self.deleted.append(list(folder_ids))
        # Subfolders cascade away with their parent, as in the backend.
        removed = [path for folder_id, path in self.folders if folder_id in folder_ids]
        self.folders = [
            (folder_id, path)
            for folder_id, path in self.folders
            if not any(
                path == parent or path.startswith(parent + os.sep) for parent in removed
            )
        ]
        return True

    def sync_folder(self, folder_id: str, folder_path: str) -> None:
        self.synced.append((folder_id, folder_path))


@pytest.fixture(autouse=True)
def stop_watcher_after_test() -> Iterator[None]:
    yield
    watcher.watcher_util_stop_folder_watcher()


def _install(monkeypatch: pytest.MonkeyPatch, backend: FakeBackend) -> None:
    monkeypatch.setattr(watcher, "db_get_all_folders_with_ids", backend.get_all_folders)
    monkeypatch.setattr(
        watcher, "watcher_util_call_delete_folders_api", backend.delete_folders
    )
    monkeypatch.setattr(
        watcher, "watcher_util_call_sync_folder_api", backend.sync_folder
    )
    monkeypatch.setattr(watcher, "watcher_util_wait_for_backend", lambda _: True)


def _make_folder(path: Path, files: int = 2) -> str:
    path.mkdir(parents=True)
    for i in range(files):
        (path / f"img{i}.jpg").write_bytes(b"x")
    return str(path)


def test_folder_with_existing_parent_counts_as_deleted(tmp_path: Path) -> None:
    present = _make_folder(tmp_path / "present")

    assert watcher.watcher_util_is_folder_deleted(present) is False
    assert watcher.watcher_util_is_folder_deleted(str(tmp_path / "gone")) is True


def test_folder_on_unreachable_parent_is_not_deleted(tmp_path: Path) -> None:
    # Looks like an unplugged drive: the whole parent is missing.
    missing = tmp_path / "unplugged" / "photos"

    assert watcher.watcher_util_is_folder_deleted(str(missing)) is False


def test_root_paths_skip_nested_folders_but_not_name_prefixes(tmp_path: Path) -> None:
    a, a_sub, a_sub_deeper = (
        tmp_path / "a",
        tmp_path / "a" / "s",
        tmp_path / "a" / "s" / "t",
    )
    prefix_sibling = tmp_path / "ab"
    folders = [
        ("1", str(a_sub_deeper)),
        ("2", str(a)),
        ("3", str(a_sub)),
        ("4", str(prefix_sibling)),
    ]

    roots = watcher.watcher_util_get_root_folder_paths(folders)

    assert sorted(roots) == sorted([str(a), str(prefix_sibling)])


def test_vanished_folder_is_deleted_instead_of_synced(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = tmp_path / "root"
    sub = root / "sub"
    kept = _make_folder(tmp_path / "kept")
    folders = [("root", str(root)), ("sub", str(sub)), ("kept", kept)]
    backend = FakeBackend(folders)
    _install(monkeypatch, backend)
    monkeypatch.setattr(watcher, "watched_folders", folders)
    # What Windows reports for a permanent delete: the contents, never the root.
    changes = {
        (Change.deleted, str(root / "img0.jpg")),
        (Change.deleted, str(sub)),
        (Change.deleted, str(sub / "img0.jpg")),
        (Change.modified, os.path.join(kept, "img0.jpg")),
    }

    restart_needed = watcher.watcher_util_handle_file_changes(changes)

    assert restart_needed is True
    # The subfolder goes with its parent, so only the root is sent.
    assert backend.deleted == [["root"]]
    assert backend.synced == [("kept", kept)]


def test_ordinary_change_syncs_without_restart(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = _make_folder(tmp_path / "photos")
    backend = FakeBackend([("photos", folder)])
    _install(monkeypatch, backend)
    monkeypatch.setattr(watcher, "watched_folders", [("photos", folder)])

    restart_needed = watcher.watcher_util_handle_file_changes(
        {(Change.added, os.path.join(folder, "new.jpg"))}
    )

    assert restart_needed is False
    assert backend.deleted == []
    assert backend.synced == [("photos", folder)]


def test_start_removes_folders_deleted_while_not_running(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gone = str(tmp_path / "gone")
    backend = FakeBackend([("gone", gone)])
    _install(monkeypatch, backend)

    started = watcher.watcher_util_start_folder_watcher()

    assert started is False  # nothing left to watch
    assert _wait_for(lambda: backend.deleted == [["gone"]])


def test_start_watches_only_root_folders(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = _make_folder(tmp_path / "root")
    sub = _make_folder(tmp_path / "root" / "sub")
    backend = FakeBackend([("root", root), ("sub", sub)])
    _install(monkeypatch, backend)
    watched_paths: Dict[str, List[str]] = {}
    monkeypatch.setattr(
        watcher,
        "watcher_util_watcher_worker",
        lambda paths: watched_paths.setdefault("paths", paths),
    )

    assert watcher.watcher_util_start_folder_watcher() is True

    assert _wait_for(lambda: "paths" in watched_paths)
    assert watched_paths["paths"] == [os.path.abspath(root)]
    # Subfolders still resolve to their own folder ID.
    assert ("sub", sub) in watcher.watched_folders


def test_deleting_watched_folder_while_running(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=watcher.__name__)
    gone = _make_folder(tmp_path / "gone")
    gone_sub = _make_folder(tmp_path / "gone" / "sub")
    kept = _make_folder(tmp_path / "kept")
    backend = FakeBackend([("gone", gone), ("sub", gone_sub), ("kept", kept)])
    _install(monkeypatch, backend)

    assert watcher.watcher_util_start_folder_watcher() is True
    time.sleep(0.5)  # let the OS watch settle before deleting
    shutil.rmtree(gone)

    assert _wait_for(lambda: backend.deleted == [["gone"]])
    # The watcher restarts itself on the remaining folder instead of dying.
    assert _wait_for(
        lambda: watcher.watcher_util_is_watcher_running()
        and watcher.watched_folders == [("kept", kept)]
    )
    # A watcher that restarts from its own thread fails to join itself.
    assert "Error stopping watcher" not in caplog.text


def test_moving_watched_folder_away_while_running(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Explorer's Delete is a move into the Recycle Bin, which reports no events.
    monkeypatch.setattr(watcher, "WATCH_TIMEOUT_MS", 200)
    monkeypatch.setattr(watcher, "FOLDER_EXISTENCE_CHECK_INTERVAL", 0.2)
    gone = _make_folder(tmp_path / "watched" / "gone")
    gone_sub = _make_folder(tmp_path / "watched" / "gone" / "sub")
    backend = FakeBackend([("gone", gone), ("sub", gone_sub)])
    _install(monkeypatch, backend)

    assert watcher.watcher_util_start_folder_watcher() is True
    time.sleep(0.5)
    # Fails on Windows if the watcher holds a handle open on the subfolder.
    os.rename(gone, tmp_path / "recycled")

    assert _wait_for(lambda: backend.deleted == [["gone"]])
    assert _wait_for(lambda: not watcher.watcher_util_is_watcher_running())
