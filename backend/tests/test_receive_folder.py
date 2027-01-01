"""Received files reach the library, through the same steps as any other folder."""

import asyncio
import io
import os
import sqlite3
import time
from concurrent.futures import Future
from pathlib import Path
from typing import Any, Callable, Dict, List, NoReturn, Optional, Tuple

import pytest
from fastapi import HTTPException
from PIL import Image
from starlette.datastructures import State

from app.config.settings import _receive_parent
from app.database.folders import (
    db_create_folders_table,
    db_delete_folders_batch,
    db_get_folder_id_from_path,
)
from app.database.images import db_create_images_table, db_exclude_and_delete_images
from app.database.videos import db_create_videos_table, db_delete_videos
from app.database.yolo_mapping import db_create_YOLO_classes_table
from app.receive import cleanup, registry, storage, uploads
from app.receive import server as receive_server
from app.receive.registry import (
    ReceiveSession,
    ReceiveState,
    receive_registry_answer,
    receive_registry_end,
    receive_registry_pair,
    receive_registry_request,
)
from app.receive.storage import receive_storage_fingerprint
from app.receive.uploads import (
    FileState,
    WantedFile,
    receive_uploads_commit,
    receive_uploads_prepare,
    receive_uploads_write,
)
from app.routes import folders as folder_routes
from app.routes import receive as receive_control
from app.schemas.folders import AddFolderRequest
from app.utils import receive as receive_utils
from app.utils.receive import receive_util_close, receive_util_create

KEY = "d" * 64
PHOTO_TAKEN = "2019:07:14 18:30:00"
SENT_AT = 1_600_000_000

# What indexing does besides reading the files. It needs the AI models.
AI_STEPS = [
    "_curate_memories",
    "_export_metadata",
    "cluster_util_attach_keyframe_faces",
    "cluster_util_face_clusters_sync",
    "image_util_process_unembedded_images",
    "image_util_process_untagged_images",
    "post_AI_tagging_enabled_sequence",
    "semantic_util_score_images",
    "semantic_util_score_videos",
    "video_util_backfill_video_faces",
    "video_util_process_unembedded_frames",
    "video_util_process_untagged_videos",
]


class RightAway:
    """An executor that does the work at once, so tests see the result."""

    def submit(self, work: Callable[..., Any], *args: Any) -> "Future[Any]":
        future: Future[Any] = Future()
        future.set_result(work(*args))
        return future


@pytest.fixture
def pictures(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The user's pictures folder, with a library of its own."""
    database, thumbnails = str(tmp_path / "library.db"), tmp_path / "thumbnails"
    for module in ("folders", "images", "videos", "yolo_mapping"):
        monkeypatch.setattr(f"app.database.{module}.DATABASE_PATH", database)
    for module in ("images", "videos"):
        monkeypatch.setattr(
            f"app.utils.{module}.THUMBNAIL_IMAGES_PATH", str(thumbnails)
        )
    for step in AI_STEPS:
        monkeypatch.setattr(folder_routes, step, lambda *args: None)
    monkeypatch.setattr(
        folder_routes, "API_util_restart_sync_microservice_watcher", lambda: True
    )
    db_create_YOLO_classes_table()
    db_create_folders_table()
    db_create_images_table()
    db_create_videos_table()

    pictures = tmp_path / "Pictures"
    share = str(pictures / "PictoShare")
    monkeypatch.setattr(storage, "RECEIVE_FOLDER_PATH", share)
    monkeypatch.setattr(receive_control, "RECEIVE_FOLDER_PATH", share)
    monkeypatch.setattr(storage, "RECEIVE_INCOMING_PATH", str(tmp_path / "receiving"))
    monkeypatch.setattr(cleanup, "_held", {})
    monkeypatch.setattr(registry, "_session", None)
    monkeypatch.setattr(uploads, "_files", {})
    monkeypatch.setattr(receive_server, "_listener", None)
    monkeypatch.setattr(receive_server, "_lifecycle_lock", asyncio.Lock())
    monkeypatch.setattr(receive_utils, "_orchestration_lock", asyncio.Lock())
    monkeypatch.setattr(receive_utils, "_CHECK_SECONDS", 0.02)
    monkeypatch.setattr(receive_utils, "_GOODBYE_SECONDS", 0)
    return pictures


@pytest.fixture
def app_state() -> State:
    return State({"executor": RightAway(), "indexing_executor": RightAway()})


def _photo(shade: int, taken: Optional[str] = None) -> bytes:
    data, exif = io.BytesIO(), Image.Exif()
    if taken:
        exif[0x0132] = taken
        exif.get_ifd(0x8769)[0x9003] = taken
    Image.new("RGB", (64, 64), (shade, 0, 0)).save(data, "JPEG", exif=exif)
    return data.getvalue()


def _video(content: int) -> bytes:
    """Not playable, but the library also lists videos it cannot decode."""
    return b"\0\0\0\x18ftypmp42" + bytes([content]) * 1000


def _ask_library(pictures: Path, question: str) -> List[Tuple[str, str]]:
    library = sqlite3.connect(str(pictures.parent / "library.db"))
    try:
        return library.execute(question).fetchall()
    finally:
        library.close()


def _shown(pictures: Path) -> Dict[str, str]:
    """The name and date of everything the library has, wherever it is."""
    date = "json_extract(metadata, '$.date_created')"
    rows = _ask_library(
        pictures,
        f"SELECT path, {date} FROM images UNION ALL SELECT path, {date} FROM videos",
    )
    return {os.path.relpath(path, pictures): date for path, date in rows}


def _send(session: ReceiveSession, name: str, data: bytes) -> str:
    """Send one file completely. Returns the name it was saved under."""
    fingerprint = receive_storage_fingerprint(io.BytesIO(data))
    wanted = WantedFile(name, len(data), fingerprint, SENT_AT)
    file = receive_uploads_prepare(session, [wanted])[0]
    receive_uploads_write(session.id, file.id, 0, data)
    saved = receive_uploads_commit(session.id, file.id)
    assert saved is not None and saved.state is FileState.SAVED
    return saved.name


async def _until_closed() -> None:
    async with asyncio.timeout(10):
        while receive_server.receive_server_port() is not None:
            await asyncio.sleep(0.02)


async def _visit(
    app_state: State, during: Callable[[ReceiveSession], object] = lambda _: None
) -> None:
    """One session from the QR code to the end, with a phone in between."""
    created = await receive_util_create(
        lambda: receive_control._refresh_library(app_state)
    )
    assert created is not None
    receive_registry_pair(created.token, created.code, KEY, "iPhone")
    receive_registry_request(created.token, KEY, 10, 10**7)
    session = receive_registry_answer(created.id, accept=True)
    assert session is not None
    await asyncio.to_thread(during, session)
    receive_registry_end(session.id, ReceiveState.COMPLETED)
    await _until_closed()


class TestWhere:
    @pytest.mark.parametrize(
        ("folders", "stays"),
        [
            (["Users", "me", "Pictures"], True),
            (["home", "me", "Bilder"], True),
            (["Photos", "My OneDrive export"], True),
            (["Users", "me", "OneDrive", "Pictures"], False),
            (["Users", "me", "OneDrive - Contoso", "Pictures"], False),
            (["Library", "CloudStorage", "onedrive-Personal", "Pictures"], False),
            (["Library", "Mobile Documents", "com~apple~CloudDocs"], False),
            (["Users", "me", "iCloudDrive", "Pictures"], False),
            (["Users", "me", "Dropbox (Personal)", "Pictures"], False),
            (["G:", "My Drive", "Pictures"], False),
            (["home", "me", "Nextcloud", "Bilder"], False),
        ],
    )
    @pytest.mark.parametrize("separator", ["/", "\\"])
    def test_a_folder_that_a_cloud_uploads_is_avoided(
        self, folders: List[str], stays: bool, separator: str
    ) -> None:
        pictures = separator.join(["", *folders])
        expected = pictures if stays else os.path.expanduser("~")
        assert _receive_parent(pictures) == expected

    @pytest.mark.skipif(os.name == "nt", reason="Windows tells the real place")
    def test_a_link_to_such_a_folder_is_avoided(self, tmp_path: Path) -> None:
        (tmp_path / "Dropbox" / "Pictures").mkdir(parents=True)
        (tmp_path / "Pictures").symlink_to(tmp_path / "Dropbox" / "Pictures")
        assert _receive_parent(str(tmp_path / "Pictures")) == os.path.expanduser("~")


class TestLibrary:
    def test_the_first_session_makes_the_folder_and_adds_it(
        self, pictures: Path, app_state: State
    ) -> None:
        asyncio.run(_visit(app_state))
        assert (pictures / "PictoShare").is_dir()
        assert db_get_folder_id_from_path(str(pictures / "PictoShare"))

    @pytest.mark.parametrize("is_watched", [False, True])
    def test_a_received_photo_is_shown_once_with_its_own_date(
        self, pictures: Path, app_state: State, is_watched: bool
    ) -> None:
        if is_watched:
            pictures.mkdir()
            (pictures / "mine.jpg").write_bytes(_photo(5, PHOTO_TAKEN))
            request = AddFolderRequest(folder_path=str(pictures))
            folder_routes.add_folder(request, app_state)

        def send(session: ReceiveSession) -> None:
            _send(session, "dated.jpg", _photo(10, PHOTO_TAKEN))
            _send(session, "undated.jpg", _photo(20))

        asyncio.run(_visit(app_state, send))
        shown = _shown(pictures)
        dated = os.path.join("PictoShare", "dated.jpg")
        undated = os.path.join("PictoShare", "undated.jpg")
        assert set(shown) == {dated, undated} | ({"mine.jpg"} if is_watched else set())
        assert shown[dated].startswith("2019-07-14")
        # The date the phone gave the file, since the photo itself has none.
        assert shown[undated].startswith("2020-09-13")
        parents = dict(
            _ask_library(pictures, "SELECT folder_id, parent_folder_id FROM folders")
        )
        share = db_get_folder_id_from_path(str(pictures / "PictoShare"))
        assert share is not None
        assert parents[share] == db_get_folder_id_from_path(str(pictures))

    def test_a_photo_the_library_missed_is_found_at_the_next_session(
        self, pictures: Path, app_state: State
    ) -> None:
        asyncio.run(_visit(app_state))
        # Saved, but PictoPy stopped before anything else happened.
        (pictures / "PictoShare" / "missed.jpg").write_bytes(_photo(10))
        assert _shown(pictures) == {}

        def look(session: ReceiveSession) -> None:
            deadline = time.monotonic() + 10
            while not _shown(pictures) and time.monotonic() < deadline:
                time.sleep(0.02)

        asyncio.run(_visit(app_state, look))
        assert list(_shown(pictures)) == [os.path.join("PictoShare", "missed.jpg")]

    @pytest.mark.parametrize("watcher_noticed", [False, True])
    def test_a_folder_deleted_during_a_transfer_comes_back(
        self, pictures: Path, app_state: State, watcher_noticed: bool
    ) -> None:
        share = pictures / "PictoShare"

        def send(session: ReceiveSession) -> None:
            assert _send(session, "before.jpg", _photo(10)) == "before.jpg"
            (share / "before.jpg").unlink()
            share.rmdir()
            if watcher_noticed:
                folder_id = db_get_folder_id_from_path(str(share))
                assert folder_id is not None
                db_delete_folders_batch([folder_id])
            assert _send(session, "after.jpg", _photo(20)) == "after.jpg"

        asyncio.run(_visit(app_state, send))
        assert [path.name for path in share.iterdir()] == ["after.jpg"]
        assert list(_shown(pictures)) == [os.path.join("PictoShare", "after.jpg")]

    @pytest.mark.parametrize("is_still_on_disk", [False, True])
    @pytest.mark.parametrize(
        ("name", "next_name"),
        [("IMG.jpg", "IMG (1).jpg"), ("IMG.mp4", "IMG (1).mp4")],
    )
    def test_the_name_of_a_removed_file_is_not_used_again(
        self,
        pictures: Path,
        app_state: State,
        name: str,
        next_name: str,
        is_still_on_disk: bool,
    ) -> None:
        share = pictures / "PictoShare"
        is_photo = name.endswith("jpg")
        make = _photo if is_photo else _video
        files = [make(10), make(200)]
        asyncio.run(_visit(app_state, lambda session: _send(session, name, files[0])))
        if is_photo:
            share_id = db_get_folder_id_from_path(str(share))
            assert share_id is not None
            ((photo_id, path),) = _ask_library(pictures, "SELECT id, path FROM images")
            assert db_exclude_and_delete_images([(path, share_id)], [photo_id])
        else:
            ((video_id, _),) = _ask_library(pictures, "SELECT id, path FROM videos")
            assert db_delete_videos([video_id], exclude_paths=True)
        if not is_still_on_disk:
            (share / name).unlink()
        assert _shown(pictures) == {}

        names: List[str] = []
        asyncio.run(
            _visit(
                app_state, lambda session: names.append(_send(session, name, files[1]))
            )
        )
        assert names == [next_name]
        assert list(_shown(pictures)) == [os.path.join("PictoShare", next_name)]

    def test_a_library_that_fails_does_not_stop_the_transfer(
        self, pictures: Path, monkeypatch: pytest.MonkeyPatch, app_state: State
    ) -> None:
        def busy(*args: object) -> NoReturn:
            raise HTTPException(500, "database is locked")

        monkeypatch.setattr(receive_control, "add_folder", busy)
        asyncio.run(
            _visit(app_state, lambda session: _send(session, "IMG.jpg", _photo(10)))
        )
        assert (pictures / "PictoShare" / "IMG.jpg").read_bytes() == _photo(10)


@pytest.mark.usefixtures("pictures")
class TestWhenTheLibraryIsRefreshed:
    def test_nothing_is_indexed_again_if_nothing_was_saved(self) -> None:
        refreshed: List[str] = []

        async def scenario() -> None:
            created = await receive_util_create(lambda: refreshed.append("once"))
            assert created is not None
            await asyncio.sleep(0.05)
            receive_registry_end(created.id, ReceiveState.STOPPED)
            await _until_closed()

        asyncio.run(scenario())
        assert refreshed == ["once"]

    def test_quitting_starts_no_new_indexing(self) -> None:
        refreshed: List[str] = []

        async def scenario() -> None:
            created = await receive_util_create(lambda: refreshed.append("once"))
            assert created is not None
            receive_registry_pair(created.token, created.code, KEY, "iPhone")
            receive_registry_request(created.token, KEY, 1, 10**6)
            session = receive_registry_answer(created.id, accept=True)
            assert session is not None
            await asyncio.to_thread(_send, session, "IMG.jpg", _photo(10))
            await receive_util_close()
            await asyncio.sleep(0.1)

        asyncio.run(scenario())
        assert refreshed == ["once"]

    def test_a_folder_that_cannot_be_used_is_reported_before_the_qr_code(
        self, pictures: Path
    ) -> None:
        refreshed: List[str] = []
        pictures.mkdir()
        (pictures / "PictoShare").write_bytes(b"a file with that name")
        with pytest.raises(OSError, match="cannot save files in"):
            asyncio.run(receive_util_create(lambda: refreshed.append("once")))
        assert receive_server.receive_server_port() is None
        assert refreshed == []
        assert list((pictures.parent / "receiving").iterdir()) == []
