import logging
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Tuple

import pytest
from watchfiles import Change

from app.utils import folder_presence, watcher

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
        self.failures_left = 0

    def get_all_folders(self) -> List[FolderIdPath]:
        return list(self.folders)

    def delete_folders(self, folder_ids: List[str]) -> bool:
        self.deleted.append(list(folder_ids))
        if self.failures_left > 0:
            self.failures_left -= 1
            return False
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
def isolated_watcher(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    # Uses monkeypatch so that it is torn down first: no watcher thread may
    # outlive the patches, or it would read the real library.
    monkeypatch.setattr(
        folder_presence, "FOLDER_VOLUMES_PATH", str(tmp_path / "volumes.json")
    )
    monkeypatch.setattr(watcher, "CLEANUP_RETRY_INTERVAL", 0.1)
    monkeypatch.setattr(watcher, "WATCH_TIMEOUT_MS", 200)
    yield
    watcher.watcher_util_stop_folder_watcher()
    for thread in threading.enumerate():
        if thread.name.startswith("watcher-"):
            thread.join(timeout=5)


@pytest.fixture
def fast_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(watcher, "FOLDER_EXISTENCE_CHECK_INTERVAL", 0.2)


def _install(monkeypatch: pytest.MonkeyPatch, backend: FakeBackend) -> None:
    monkeypatch.setattr(watcher, "db_get_all_folders_with_ids", backend.get_all_folders)
    monkeypatch.setattr(
        watcher, "watcher_util_call_delete_folders_api", backend.delete_folders
    )
    monkeypatch.setattr(
        watcher, "watcher_util_call_sync_folder_api", backend.sync_folder
    )
    monkeypatch.setattr(watcher, "watcher_util_is_backend_ready", lambda: True)


def _start_and_wait_until_watching(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start the watcher and wait until changes on disk are certain to be seen."""
    watching = threading.Event()
    real_watch = watcher.watch

    def signalling_watch(*args: Any, **kwargs: Any) -> Iterator[Any]:
        # The first timeout is only yielded once the native watch is in place.
        for changes in real_watch(*args, **kwargs):
            watching.set()
            yield changes

    monkeypatch.setattr(watcher, "watch", signalling_watch)
    assert watcher.watcher_util_start_folder_watcher() is True
    assert watching.wait(10)


def _make_folder(path: Path, files: int = 2) -> str:
    path.mkdir(parents=True)
    for i in range(files):
        (path / f"img{i}.jpg").write_bytes(b"x")
    return str(path)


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
    _make_folder(sub)
    folder_presence.folder_util_record_volumes([str(root), str(sub)])
    shutil.rmtree(root)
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


def test_subfolder_added_by_a_sync_does_not_keep_its_deleted_parent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Off the Windows system drive, a folder never recorded counts as uncertain.
    monkeypatch.setattr(folder_presence, "_is_on_windows_system_drive", lambda _: False)
    root = _make_folder(tmp_path / "root")
    folder_presence.folder_util_record_volumes([root])
    backend = FakeBackend([("root", root)])
    _install(monkeypatch, backend)
    monkeypatch.setattr(watcher, "watched_folders", [("root", root)])
    sub = _make_folder(tmp_path / "root" / "sub")
    monkeypatch.setattr(
        watcher,
        "watcher_util_call_sync_folder_api",
        lambda *_: backend.folders.append(("sub", sub)),
    )

    watcher.watcher_util_handle_file_changes({(Change.added, sub)})
    shutil.rmtree(root)

    assert watcher.watcher_util_remove_deleted_folders() is True
    assert backend.folders == []


def test_start_removes_folders_deleted_while_not_running(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gone = _make_folder(tmp_path / "gone")
    folder_presence.folder_util_record_volumes([gone])
    shutil.rmtree(gone)
    backend = FakeBackend([("gone", gone)])
    backend.failures_left = 2  # retried even though no watcher is running
    _install(monkeypatch, backend)

    started = watcher.watcher_util_start_folder_watcher()

    assert started is False  # nothing left to watch
    assert _wait_for(lambda: backend.folders == [])
    assert backend.deleted == [["gone"]] * 3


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
        lambda paths, *_: watched_paths.setdefault("paths", paths),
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

    _start_and_wait_until_watching(monkeypatch)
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
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fast_checks: None
) -> None:
    # Explorer's Delete is a move into the Recycle Bin, which reports no events.
    gone = _make_folder(tmp_path / "watched" / "gone")
    gone_sub = _make_folder(tmp_path / "watched" / "gone" / "sub")
    backend = FakeBackend([("gone", gone), ("sub", gone_sub)])
    _install(monkeypatch, backend)

    _start_and_wait_until_watching(monkeypatch)
    # Fails on Windows if the watcher holds a handle open on the subfolder.
    os.rename(gone, tmp_path / "recycled")

    assert _wait_for(lambda: backend.deleted == [["gone"]])
    assert _wait_for(lambda: not watcher.watcher_util_is_watcher_running())


def test_failed_removal_is_retried_while_running(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fast_checks: None
) -> None:
    gone = _make_folder(tmp_path / "gone")
    kept = _make_folder(tmp_path / "kept")
    backend = FakeBackend([("gone", gone), ("kept", kept)])
    backend.failures_left = 3
    _install(monkeypatch, backend)

    _start_and_wait_until_watching(monkeypatch)
    shutil.rmtree(gone)

    assert _wait_for(lambda: backend.folders == [("kept", kept)])
    assert backend.deleted == [["gone"]] * 4


def test_folder_restored_while_waiting_for_backend_is_kept(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = tmp_path / "photos"
    _make_folder(folder)
    folder_presence.folder_util_record_volumes([str(folder)])
    shutil.rmtree(folder)
    backend = FakeBackend([("photos", str(folder))])
    _install(monkeypatch, backend)

    def restore_then_ready() -> bool:
        folder.mkdir()
        return True

    monkeypatch.setattr(watcher, "watcher_util_is_backend_ready", restore_then_ready)

    assert watcher.watcher_util_remove_deleted_folders() is False
    assert backend.deleted == []


def test_stop_cancels_a_queued_restart(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gone = _make_folder(tmp_path / "gone")
    kept = _make_folder(tmp_path / "kept")
    backend = FakeBackend([("gone", gone), ("kept", kept)])
    _install(monkeypatch, backend)
    deleting, finish_delete = threading.Event(), threading.Event()

    def slow_delete(folder_ids: List[str]) -> bool:
        deleting.set()
        finish_delete.wait(5)
        return backend.delete_folders(folder_ids)

    monkeypatch.setattr(watcher, "watcher_util_call_delete_folders_api", slow_delete)

    _start_and_wait_until_watching(monkeypatch)
    shutil.rmtree(gone)
    assert deleting.wait(10)
    worker_stop_event = watcher.stop_event
    stopping = threading.Thread(target=watcher.watcher_util_stop_folder_watcher)
    stopping.start()
    # Stop must hold the lock before the worker gets to queue its restart.
    assert worker_stop_event.wait(5)
    finish_delete.set()
    stopping.join()

    assert not _wait_for(watcher.watcher_util_is_watcher_running, timeout=1)


def test_worker_outliving_a_stop_is_not_revived_by_the_next_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(watcher, "STOP_TIMEOUT", 0.1)
    folder = _make_folder(tmp_path / "photos")
    backend = FakeBackend([("photos", folder)])
    _install(monkeypatch, backend)
    syncing, finish_sync = threading.Event(), threading.Event()

    def slow_sync(*_: Any) -> None:
        syncing.set()
        finish_sync.wait(10)

    monkeypatch.setattr(watcher, "watcher_util_call_sync_folder_api", slow_sync)

    _start_and_wait_until_watching(monkeypatch)
    old_worker = watcher.watcher_thread
    assert old_worker is not None
    Path(folder, "new.jpg").write_bytes(b"x")
    assert syncing.wait(10)

    assert watcher.watcher_util_restart_folder_watcher() is True
    finish_sync.set()

    assert _wait_for(lambda: not old_worker.is_alive(), timeout=5)
    assert watcher.watcher_util_is_watcher_running()
