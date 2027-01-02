"""
PictoPy is stopped at every step of a transfer, and then started again.

Each stop is a real process that ends without any cleaning up, right before one
of the operations it does on the disk. Afterwards everything is sent again, and
the library is compared with what is really there.
"""

import io
import os
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Set

import pytest
from PIL import Image

from app.database.folders import db_create_folders_table, db_insert_folder
from app.database.images import db_create_images_table, db_get_images_by_folder_ids
from app.database.videos import db_create_videos_table, db_get_videos_by_folder_ids
from app.database.yolo_mapping import db_create_YOLO_classes_table
from app.receive import cleanup, registry, storage, uploads
from app.receive.cleanup import receive_cleanup_claim, receive_cleanup_leftovers
from app.receive.registry import (
    ReceiveState,
    receive_registry_answer,
    receive_registry_create,
    receive_registry_end,
    receive_registry_pair,
    receive_registry_request,
)
from app.receive.storage import receive_storage_fingerprint
from app.receive.uploads import (
    FileState,
    WantedFile,
    receive_uploads_close,
    receive_uploads_commit,
    receive_uploads_prepare,
    receive_uploads_write,
)
from app.utils.images import image_util_process_folder_images
from app.utils.videos import video_util_process_folder_videos

KEY = "a" * 64
_NEVER = 0
_PIECES = 2
_STOPPED = 7


class Item(NamedTuple):
    name: str
    data: bytes


def _photo(shade: int) -> bytes:
    data = io.BytesIO()
    Image.new("RGB", (64, 64), (shade, 0, 0)).save(data, "JPEG")
    return data.getvalue()


# Two photos share a name, so the search for a free one is interrupted as well.
ITEMS = [
    Item("IMG.jpg", _photo(10)),
    Item("clip.mp4", b"\0\0\0\x18ftypmp42" + bytes(range(256)) * 200),
    Item("IMG.jpg", _photo(200)),
]


def _transfer(at_once: bool, on_saved: Callable[[int, str], None]) -> None:
    """
    A whole session with every file, as the phone and the server run it.

    A file that is already here is not sent.
    """
    created = receive_registry_create()
    assert created is not None
    receive_registry_pair(created.token, created.code, KEY, "iPhone")
    receive_registry_request(created.token, KEY, len(ITEMS), 10**6)
    session = receive_registry_answer(created.id, accept=True)
    assert session is not None
    receive_cleanup_claim(session.id)
    files = receive_uploads_prepare(
        session,
        [
            WantedFile(
                name=item.name,
                size=len(item.data),
                fingerprint=receive_storage_fingerprint(io.BytesIO(item.data)),
                modified_at=1.6e9,
            )
            for item in ITEMS
        ],
    )

    def send(number: int) -> None:
        if files[number].state is FileState.DUPLICATE:
            return
        data, file_id = ITEMS[number].data, files[number].id
        size = len(data) // _PIECES + 1
        for offset in range(0, len(data), size):
            receive_uploads_write(
                session.id, file_id, offset, data[offset : offset + size]
            )
        file = receive_uploads_commit(session.id, file_id)
        assert file is not None and file.state is FileState.SAVED
        on_saved(number, file.name)

    with ThreadPoolExecutor(len(ITEMS) if at_once else 1) as pool:
        list(pool.map(send, range(len(ITEMS))))
    receive_registry_end(session.id, ReceiveState.COMPLETED)
    receive_uploads_close(session.id)


def _use_folders(base: str) -> None:
    storage.RECEIVE_INCOMING_PATH = os.path.join(base, "receiving")
    storage.RECEIVE_FOLDER_PATH = os.path.join(base, "PictoShare")


def _pretend_other_drive() -> None:
    move = storage._move_without_replacing

    def between_drives(source: Path, target: Path) -> None:
        if source.parent != target.parent:
            raise OSError(storage.errno.EXDEV, "Cross-device link")
        move(source, target)

    storage._move_without_replacing = between_drives


def run_until_stopped() -> None:
    """Runs in a process of its own. Prints every file the phone gets a tick for."""
    base, stop_at, other_drive, at_once = sys.argv[1:]
    _use_folders(base)
    _use_library(Path(base).parent, pytest.MonkeyPatch())
    if other_drive:
        _pretend_other_drive()
    steps = 0
    counting = threading.Lock()

    def step() -> None:
        nonlocal steps
        with counting:
            steps += 1
            if steps == int(stop_at):
                os._exit(_STOPPED)

    def before_disk_work(event: str, args: tuple[object, ...]) -> None:
        paths = [str(arg) for arg in args if isinstance(arg, (str, os.PathLike))]
        # Deleting a folder names the files in it without their folder.
        if event in ("os.remove", "os.rmdir") or any(base in path for path in paths):
            step()

    def tick(number: int, name: str) -> None:
        step()
        with counting:
            print(f"{number} {name}", flush=True)

    sys.addaudithook(before_disk_work)
    _transfer(bool(at_once), tick)
    print(f"steps {steps}", flush=True)


class Run(NamedTuple):
    base: Path
    # The number of each file with a tick, and the name it was saved under.
    ticked: Dict[int, str]
    steps: int


def _run(base: Path, stop_at: int, other_drive: bool, at_once: bool) -> Run:
    base.mkdir()
    process = subprocess.run(
        [
            sys.executable,
            "-c",
            "from tests.test_receive_recovery import run_until_stopped;"
            "run_until_stopped()",
            str(base),
            str(stop_at),
            "yes" if other_drive else "",
            "yes" if at_once else "",
        ],
        cwd=Path(__file__).parent.parent,
        # The image libraries would start a thread per processor in every run.
        env={**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert process.returncode == (_STOPPED if stop_at else 0), process.stderr
    lines = [line.split(" ", 1) for line in process.stdout.splitlines()]
    return Run(
        base=base,
        ticked={int(first): rest for first, rest in lines if first != "steps"},
        steps=sum(int(rest) for first, rest in lines if first == "steps"),
    )


def _scan(folder: Path) -> Set[str]:
    """Let the library look at the folder. Returns the names of what it shows."""
    if not folder.exists():
        return set()
    folder_id = db_insert_folder(str(folder))
    image_util_process_folder_images([(str(folder), folder_id, False)])
    video_util_process_folder_videos([(str(folder), folder_id, False)])
    photos = db_get_images_by_folder_ids([folder_id])
    videos = db_get_videos_by_folder_ids([folder_id])
    return {Path(path).name for _, path, _ in [*photos, *videos]}


def _check_after_restart(run: Run) -> None:
    folder = run.base / "PictoShare"
    originals = [item.data for item in ITEMS]
    # The library can look at any time, also before anything is cleaned up.
    shown_after_stop = _scan(folder)
    _use_folders(str(run.base))
    receive_cleanup_leftovers()

    incoming = run.base / "receiving"
    assert not incoming.exists() or list(incoming.iterdir()) == []
    saved = (
        {p.name: p.read_bytes() for p in folder.iterdir()} if folder.exists() else {}
    )
    # Nothing half finished, whether or not it had a tick.
    assert all(data in originals for data in saved.values())
    assert not any(name.startswith(".") for name in saved)
    for number, name in run.ticked.items():
        assert saved[name] == ITEMS[number].data
    assert shown_after_stop == set(saved)

    sent: List[str] = []
    _transfer(at_once=False, on_saved=lambda number, name: sent.append(name))
    after = {p.name: p.read_bytes() for p in folder.iterdir()}
    # Only what was missing is sent, so every file is there exactly once.
    assert len(sent) == len(ITEMS) - len(saved)
    assert saved.items() <= after.items()
    assert sorted(after.values()) == sorted(originals)
    assert _scan(folder) == set(after)
    assert list(incoming.iterdir()) == []


def _use_library(base: Path, patch: pytest.MonkeyPatch) -> None:
    for module in ("folders", "images", "videos", "yolo_mapping"):
        patch.setattr(f"app.database.{module}.DATABASE_PATH", str(base / "library.db"))
    for module in ("images", "videos"):
        patch.setattr(
            f"app.utils.{module}.THUMBNAIL_IMAGES_PATH", str(base / "thumbnails")
        )


@pytest.fixture(autouse=True)
def clean_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _use_library(tmp_path, monkeypatch)
    db_create_YOLO_classes_table()
    db_create_folders_table()
    db_create_images_table()
    db_create_videos_table()
    monkeypatch.setattr(cleanup, "_held", {})
    monkeypatch.setattr(registry, "_session", None)
    monkeypatch.setattr(uploads, "_files", {})
    # So that both are put back after _use_folders.
    monkeypatch.setattr(storage, "RECEIVE_INCOMING_PATH", "")
    monkeypatch.setattr(storage, "RECEIVE_FOLDER_PATH", "")


@pytest.mark.parametrize("at_once", [False, True], ids=["in turn", "at once"])
@pytest.mark.parametrize("other_drive", [False, True], ids=["one drive", "two drives"])
def test_stopping_at_any_step_loses_nothing_and_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, other_drive: bool, at_once: bool
) -> None:
    complete = _run(tmp_path / "complete", _NEVER, other_drive, at_once)
    assert sorted(complete.ticked) == [0, 1, 2]
    assert complete.steps > 30
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        runs = list(
            pool.map(
                lambda stop_at: _run(
                    tmp_path / str(stop_at), stop_at, other_drive, at_once
                ),
                # Files that arrive at once interrupt each other differently every
                # time, so fewer stops say as much.
                range(1, complete.steps + 1, 4 if at_once else 1),
            )
        )
    left_something = 0
    for run in [complete, *runs]:
        left_something += any((run.base / "receiving").glob("*/*"))
        # Each run starts with an empty library of its own.
        shutil.copy(tmp_path / "library.db", run.base)
        _use_library(run.base, monkeypatch)
        _check_after_restart(run)
    # Otherwise the runs were not really interrupted.
    assert left_something > len(runs) / 2
