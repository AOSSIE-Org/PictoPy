"""Files that are already on this computer are not sent again."""

import io
import json
import os
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import BinaryIO, Dict, List, NoReturn, Optional, Tuple

import pytest

from app.database.folders import db_create_folders_table, db_insert_folder
from app.database.images import (
    db_bulk_insert_images,
    db_create_images_table,
    db_exclude_and_delete_images,
)
from app.database.videos import db_bulk_upsert_videos, db_create_videos_table
from app.database.yolo_mapping import db_create_YOLO_classes_table
from app.receive import cleanup, library, registry, storage, uploads
from app.receive.registry import (
    ReceiveSession,
    ReceiveState,
    receive_registry_answer,
    receive_registry_create,
    receive_registry_end,
    receive_registry_pair,
    receive_registry_request,
)
from app.receive.storage import receive_storage_fingerprint
from app.receive.uploads import (
    FailReason,
    FileState,
    ReceiveFile,
    WantedFile,
    receive_uploads_commit,
    receive_uploads_prepare,
    receive_uploads_write,
)

KEY = "e" * 64
# Content that passes for a video, so the tests need no real photos.
VIDEO = b"\0\0\0\x18ftypmp42" + b"the same video" * 50


@pytest.fixture(autouse=True)
def folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The PictoShare folder, next to an empty library."""
    for module in ("folders", "images", "videos", "yolo_mapping"):
        monkeypatch.setattr(
            f"app.database.{module}.DATABASE_PATH", str(tmp_path / "library.db")
        )
    db_create_YOLO_classes_table()
    db_create_folders_table()
    db_create_images_table()
    db_create_videos_table()
    monkeypatch.setattr(registry, "_session", None)
    monkeypatch.setattr(uploads, "_files", {})
    monkeypatch.setattr(cleanup, "_held", {})
    monkeypatch.setattr(storage, "RECEIVE_INCOMING_PATH", str(tmp_path / "receiving"))
    monkeypatch.setattr(storage, "RECEIVE_FOLDER_PATH", str(tmp_path / "PictoShare"))
    (tmp_path / "PictoShare").mkdir()
    return tmp_path / "PictoShare"


@pytest.fixture
def camera(tmp_path: Path) -> Path:
    """A folder the user added to the library long ago."""
    (tmp_path / "Camera").mkdir()
    db_insert_folder(str(tmp_path / "Camera"), folder_id="camera")
    return tmp_path / "Camera"


def _index(path: Path, metadata: Optional[str] = None) -> None:
    """Put a file into the library the way a scan does."""
    if metadata is None:
        metadata = json.dumps({"file_size": path.stat().st_size})
    if path.suffix == ".mp4":
        db_bulk_upsert_videos(
            [
                {
                    "id": path.name,
                    "path": str(path),
                    "folder_id": "camera",
                    "thumbnailPath": None,
                    "metadata": metadata,
                    "isTagged": False,
                    "captured_at": None,
                }
            ]
        )
        return
    db_bulk_insert_images(
        [
            {
                "id": path.name,
                "path": str(path),
                "folder_id": "camera",
                "thumbnailPath": f"{path}.thumbnail",
                "metadata": metadata,
                "isTagged": False,
                "isEmbedded": False,
                "latitude": None,
                "longitude": None,
                "captured_at": None,
            }
        ]
    )


def _session() -> ReceiveSession:
    created = receive_registry_create()
    assert created is not None
    receive_registry_pair(created.token, created.code, KEY, "iPhone")
    receive_registry_request(created.token, KEY, 10, 10**9)
    session = receive_registry_answer(created.id, accept=True)
    assert session is not None
    return session


def _wanted(data: bytes, name: str = "clip.mp4") -> WantedFile:
    return WantedFile(name, len(data), receive_storage_fingerprint(io.BytesIO(data)))


def _ask(
    data: bytes, session: Optional[ReceiveSession] = None, name: str = "clip.mp4"
) -> ReceiveFile:
    return receive_uploads_prepare(session or _session(), [_wanted(data, name)])[0]


def _send(session: ReceiveSession, data: bytes, name: str = "clip.mp4") -> ReceiveFile:
    file = _ask(data, session, name)
    receive_uploads_write(session.id, file.id, 0, data)
    saved = receive_uploads_commit(session.id, file.id)
    assert saved is not None
    return saved


def _end(session: ReceiveSession) -> None:
    receive_registry_end(session.id, ReceiveState.COMPLETED)


def _contents(folder: Path) -> Dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


class TestInTheLibrary:
    @pytest.mark.parametrize("name", ["old name.jpg", "old name.mp4"])
    def test_it_is_not_sent_again(self, folder: Path, camera: Path, name: str) -> None:
        (camera / name).write_bytes(VIDEO)
        _index(camera / name)
        session = _session()
        file = _ask(VIDEO, session, name="new name" + name[-4:])
        assert (file.state, file.reason) == (FileState.DUPLICATE, None)
        # A phone that sends it anyway changes nothing.
        assert receive_uploads_write(session.id, file.id, 0, VIDEO) == file
        assert receive_uploads_commit(session.id, file.id) == file
        assert _contents(folder) == {}

    def test_only_exactly_the_same_file_counts(self, camera: Path) -> None:
        (camera / "a.mp4").write_bytes(VIDEO)
        _index(camera / "a.mp4")
        assert _ask(VIDEO[:-1] + b"!").state is FileState.UPLOADING

    def test_a_file_that_is_gone_is_accepted(self, camera: Path) -> None:
        (camera / "a.mp4").write_bytes(VIDEO)
        _index(camera / "a.mp4")
        (camera / "a.mp4").unlink()
        assert _ask(VIDEO).state is FileState.UPLOADING

    def test_a_file_that_was_replaced_is_accepted(self, camera: Path) -> None:
        path = camera / "a.mp4"
        path.write_bytes(VIDEO)
        _index(path)
        session = _session()
        assert _ask(VIDEO, session).state is FileState.DUPLICATE
        _end(session)
        path.write_bytes(b"x" * len(VIDEO))
        os.utime(path, (1, 1))
        assert _ask(VIDEO).state is FileState.UPLOADING

    def test_a_replaced_file_with_the_same_date_is_accepted(self, camera: Path) -> None:
        path, other = camera / "a.mp4", camera / "b.mp4"
        path.write_bytes(VIDEO)
        os.utime(path, (1, 1))
        _index(path)
        session = _session()
        assert _ask(VIDEO, session).state is FileState.DUPLICATE
        _end(session)
        other.write_bytes(b"x" * len(VIDEO))
        os.utime(other, (1, 1))
        other.replace(path)
        assert _ask(VIDEO).state is FileState.UPLOADING

    @pytest.mark.parametrize(
        "metadata", ["", "{", "[]", "{}", '{"file_size": null}', '{"file_size": [1]}']
    )
    def test_an_entry_without_a_size_is_skipped(
        self, camera: Path, metadata: str
    ) -> None:
        for name in ("a.mp4", "a.jpg", "b.mp4"):
            (camera / name).write_bytes(VIDEO)
        _index(camera / "a.mp4", metadata)
        _index(camera / "a.jpg", metadata)
        assert _ask(VIDEO).state is FileState.UPLOADING
        registry._session = None
        _index(camera / "b.mp4")
        assert _ask(VIDEO).state is FileState.DUPLICATE


class TestReceivedBefore:
    def test_a_file_saved_right_before_a_crash_is_skipped(self, folder: Path) -> None:
        # The phone never got its tick, and the library has not seen it yet.
        (folder / "clip.mp4").write_bytes(VIDEO)
        assert _ask(VIDEO).state is FileState.DUPLICATE

    def test_a_copy_that_was_never_finished_does_not_count(self, folder: Path) -> None:
        # Complete, but the cleaning will delete it as soon as it can.
        (folder / f".{'a' * 16}-{'b' * 16}.part").write_bytes(VIDEO)
        assert _ask(VIDEO).state is FileState.UPLOADING

    @pytest.mark.skipif(sys.platform == "win32", reason="Needs a special permission")
    def test_a_broken_link_does_not_hide_the_other_files(self, folder: Path) -> None:
        for number in range(20):
            (folder / f"{number}.mp4").write_bytes(VIDEO + b"%d" % number)
            (folder / f"link {number}.mp4").symlink_to(folder / "nothing")
        files = [_wanted(VIDEO + b"%d" % number) for number in range(10)]
        states = [file.state for file in receive_uploads_prepare(_session(), files)]
        assert states == [FileState.DUPLICATE] * 10

    def test_a_deleted_file_can_be_sent_again(self, folder: Path) -> None:
        first = _session()
        _send(first, VIDEO)
        _end(first)
        second = _session()
        assert _ask(VIDEO, second).state is FileState.DUPLICATE
        _end(second)
        (folder / "clip.mp4").unlink()
        assert _send(_session(), VIDEO).state is FileState.SAVED
        assert _contents(folder) == {"clip.mp4": VIDEO}

    def test_a_file_removed_from_the_library_can_be_sent_again(
        self, folder: Path, camera: Path
    ) -> None:
        # Removed, but still on the disk.
        (folder / "clip.mp4").write_bytes(VIDEO)
        db_exclude_and_delete_images([(str(folder / "clip.mp4"), "camera")], [])
        assert _send(_session(), VIDEO).name == "clip (1).mp4"

    def test_the_same_photo_picked_twice_is_sent_once(self, folder: Path) -> None:
        session = _session()
        both = [_wanted(VIDEO, "a.mp4"), _wanted(VIDEO, "copy of a.mp4")]
        first, second = receive_uploads_prepare(session, both)
        assert first == second and first.state is FileState.UPLOADING
        saved = _send(session, VIDEO)
        assert saved.id == first.id
        # It was sent in this session, so it still counts as sent.
        assert receive_uploads_prepare(session, both) == [saved, saved]
        assert _contents(folder) == {"a.mp4": VIDEO}


class TestLimits:
    def test_a_duplicate_needs_no_space_and_counts_as_done(
        self, folder: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(uploads, "receive_storage_free_bytes", lambda **_: 10)
        (folder / "clip.mp4").write_bytes(VIDEO)
        session = _session()
        small = _wanted(b"\0\0\0\x18ftyp12", "small.mp4")
        for _ in range(2):
            files = receive_uploads_prepare(session, [_wanted(VIDEO), small])
            assert [file.state for file in files] == [
                FileState.DUPLICATE,
                FileState.UPLOADING,
            ]
        assert files[0].received == len(VIDEO)

    def test_it_still_counts_as_one_of_the_files(self, folder: Path) -> None:
        (folder / "clip.mp4").write_bytes(VIDEO)
        session = _session()
        others = [_wanted(b"%d" % n * 9, f"{n}.mp4") for n in range(10)]
        receive_uploads_prepare(session, others)
        assert _ask(VIDEO, session).reason is FailReason.NOT_ACCEPTED

    def test_an_unreadable_database_does_not_stop_the_transfer(
        self, folder: Path, camera: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def unreadable() -> NoReturn:
            raise sqlite3.OperationalError("unable to open database file")

        (camera / "a.mp4").write_bytes(VIDEO)
        _index(camera / "a.mp4")
        (folder / "b.mp4").write_bytes(VIDEO + b"2")
        monkeypatch.setattr(library, "db_get_all_folder_ids", unreadable)
        monkeypatch.setattr(library, "db_get_excluded_image_paths", unreadable)
        session = _session()
        # At worst it is here twice. Files in the folder itself are still found.
        assert _send(session, VIDEO).state is FileState.SAVED
        assert _ask(VIDEO + b"2", session).state is FileState.DUPLICATE


class TestReading:
    @pytest.fixture
    def read(self, monkeypatch: pytest.MonkeyPatch) -> List[str]:
        """The files whose content was read."""
        names: List[str] = []

        def record(file: BinaryIO) -> str:
            names.append(Path(file.name).name)
            # Long enough for others to ask meanwhile.
            time.sleep(0.05)
            return receive_storage_fingerprint(file)

        monkeypatch.setattr(library, "receive_storage_fingerprint", record)
        return names

    def test_only_files_of_the_same_size_are_read(
        self, camera: Path, read: List[str]
    ) -> None:
        for number in range(5):
            (camera / f"{number}.mp4").write_bytes(VIDEO + b"x" * number)
            _index(camera / f"{number}.mp4")
        _ask(VIDEO[:-1] + b"!")
        assert read == ["0.mp4"]

    def test_a_phone_that_asks_again_does_not_start_it_over(
        self, camera: Path, read: List[str]
    ) -> None:
        (camera / "a.mp4").write_bytes(VIDEO)
        _index(camera / "a.mp4")
        session = _session()
        with ThreadPoolExecutor(4) as pool:
            files = list(pool.map(lambda _: _ask(VIDEO, session), range(8)))
        assert {file.state for file in files} == {FileState.DUPLICATE}
        assert len({file.id for file in files}) == 1
        assert read == ["a.mp4"]

    def test_other_files_continue_while_a_large_one_is_read(
        self, camera: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (camera / "a.mp4").write_bytes(VIDEO)
        _index(camera / "a.mp4")
        session = _session()
        other = _ask(b"another video", session)
        reading, may_finish = threading.Event(), threading.Event()

        def slowly(path: str, version: Tuple[int, ...]) -> str:
            reading.set()
            assert may_finish.wait(10)
            return ""

        monkeypatch.setattr(library, "_fingerprint", slowly)
        asking = threading.Thread(target=_ask, args=(VIDEO, session))
        asking.start()
        assert reading.wait(10)
        written = receive_uploads_write(session.id, other.id, 0, b"another")
        assert written is not None and written.received == len(b"another")
        assert asking.is_alive()
        may_finish.set()
        asking.join()
