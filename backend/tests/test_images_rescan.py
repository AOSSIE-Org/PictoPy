"""
The watcher calls sync-folder on any file change, so the folder walk reruns
constantly over folders that are almost entirely unchanged. These cover the
check that keeps it from rereading and re-thumbnailing every file each time.
"""

import datetime
import json
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any, Iterator, List

import pytest
from PIL import Image

from app.database.folders import db_create_folders_table
from app.database.images import (
    ImageRecord,
    ImageSyncState,
    db_bulk_insert_images,
    db_create_images_table,
    db_get_image_by_id,
    db_get_image_sync_state_by_folder_ids,
    db_relocate_images,
    db_toggle_image_favourite_status,
)
from app.database.yolo_mapping import db_create_YOLO_classes_table
from app.utils.images import (
    EXIF_IFD_POINTER,
    image_util_extract_metadata,
    image_util_generate_thumbnail,
    image_util_is_unchanged,
    image_util_prepare_image_records,
    image_util_process_folder_images,
)


@pytest.fixture(scope="function")
def test_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Point the image/folder DB modules at a fresh tempfile database."""
    db_fd, db_path = tempfile.mkstemp()
    os.close(db_fd)

    monkeypatch.setattr("app.config.settings.DATABASE_PATH", db_path)
    monkeypatch.setattr("app.database.images.DATABASE_PATH", db_path)
    monkeypatch.setattr("app.database.folders.DATABASE_PATH", db_path)
    monkeypatch.setattr("app.database.yolo_mapping.DATABASE_PATH", db_path)

    db_create_YOLO_classes_table()  # mappings (image_classes FK target)
    db_create_folders_table()  # folders (images.folder_id FK target)
    db_create_images_table()

    yield db_path

    os.unlink(db_path)


@pytest.fixture
def folder(test_db: str) -> str:
    """Insert a folder row to satisfy the images.folder_id FK."""
    conn = sqlite3.connect(test_db)
    conn.execute(
        "INSERT INTO folders (folder_id, folder_path, last_modified_time, AI_Tagging) "
        "VALUES (?, ?, 0, 1)",
        ("folder-1", "/photos"),
    )
    conn.commit()
    conn.close()
    return "folder-1"


def _photo(path, colour=(10, 20, 30)) -> str:
    """Write a real JPEG; the walk opens and verifies every candidate file."""
    Image.new("RGB", (8, 8), colour).save(path, "JPEG")
    return str(path)


def _thumbnail(path) -> str:
    Image.new("RGB", (4, 4), "white").save(path, "JPEG")
    return str(path)


def _state(photo: str, thumbnail: str, **overrides: Any) -> ImageSyncState:
    """The sync state a previous scan would have recorded for an untouched file."""
    stats = os.stat(photo)
    recorded = ImageSyncState(
        thumbnailPath=thumbnail,
        file_size=stats.st_size,
        file_mtime=int(stats.st_mtime),
        date_source=None,
    )
    recorded.update(overrides)  # type: ignore[typeddict-item]
    return recorded


def _image_id(test_db: str, path) -> str:
    conn = sqlite3.connect(test_db)
    try:
        return conn.execute(
            "SELECT id FROM images WHERE path = ?", (str(path),)
        ).fetchone()[0]
    finally:
        conn.close()


class TestIsUnchanged:
    def test_matching_size_and_mtime_is_unchanged(self, tmp_path):
        photo = _photo(tmp_path / "a.jpg")
        thumb = _thumbnail(tmp_path / "thumb.jpg")
        assert image_util_is_unchanged(photo, _state(photo, thumb)) is True

    def test_a_rewritten_file_is_changed(self, tmp_path):
        photo = _photo(tmp_path / "a.jpg")
        thumb = _thumbnail(tmp_path / "thumb.jpg")
        recorded = _state(photo, thumb)

        os.utime(photo, (0, 0))

        assert image_util_is_unchanged(photo, recorded) is False

    def test_a_resized_file_is_changed(self, tmp_path):
        photo = _photo(tmp_path / "a.jpg")
        thumb = _thumbnail(tmp_path / "thumb.jpg")
        recorded = _state(photo, thumb, file_size=999999)
        assert image_util_is_unchanged(photo, recorded) is False

    def test_a_missing_thumbnail_forces_a_reread(self, tmp_path):
        """Skipping means keeping the old thumbnail, so it has to still exist."""
        photo = _photo(tmp_path / "a.jpg")
        recorded = _state(photo, str(tmp_path / "gone.jpg"))
        assert image_util_is_unchanged(photo, recorded) is False

    def test_a_half_written_thumbnail_forces_a_reread(self, tmp_path):
        photo = _photo(tmp_path / "a.jpg")
        truncated = tmp_path / "thumb.jpg"
        truncated.write_bytes(b"")
        assert image_util_is_unchanged(photo, _state(photo, str(truncated))) is False

    def test_a_row_predating_mtime_tracking_is_reread(self, tmp_path):
        """Shipped databases have file_size but no file_mtime; reread them once."""
        photo = _photo(tmp_path / "a.jpg")
        thumb = _thumbnail(tmp_path / "thumb.jpg")
        assert (
            image_util_is_unchanged(photo, _state(photo, thumb, file_mtime=None))
            is False
        )

    @pytest.mark.parametrize(
        "date_source, has_sidecar, expected",
        [
            ("filesystem", False, True),
            ("filesystem", True, False),
            ("exif", True, True),
        ],
    )
    def test_a_late_sidecar_rereads_only_a_filesystem_dated_photo(
        self, tmp_path: Path, date_source: str, has_sidecar: bool, expected: bool
    ) -> None:
        photo = _photo(tmp_path / "a.jpg")
        thumb = _thumbnail(tmp_path / "thumb.jpg")
        if has_sidecar:
            (tmp_path / "a.jpg.supplemental-metadata.json").write_text(
                '{"photoTakenTime": {"timestamp": "1600000000"}}'
            )
        recorded = _state(photo, thumb, date_source=date_source)
        assert image_util_is_unchanged(photo, recorded) is expected

    def test_an_unparseable_exif_date_falls_back_to_the_sidecar(
        self, tmp_path: Path
    ) -> None:
        image = Image.new("RGB", (8, 8))
        exif = image.getexif()
        exif[EXIF_IFD_POINTER] = {0x9003: "0000:00:00 00:00:00"}  # DateTimeOriginal
        image.save(tmp_path / "a.jpg", exif=exif)
        (tmp_path / "a.jpg.supplemental-metadata.json").write_text(
            '{"photoTakenTime": {"timestamp": "1600000000"}}'
        )
        photo = str(tmp_path / "a.jpg")

        metadata = image_util_extract_metadata(photo)
        assert metadata["date_source"] == "sidecar"
        assert metadata["date_created"] == (
            datetime.datetime.fromtimestamp(1600000000).isoformat()
        )
        thumb = _thumbnail(tmp_path / "thumb.jpg")
        recorded = _state(photo, thumb, date_source=metadata["date_source"])
        assert image_util_is_unchanged(photo, recorded) is True

    def test_an_unknown_path_is_changed(self, tmp_path):
        assert image_util_is_unchanged(str(tmp_path / "a.jpg"), None) is False

    def test_a_file_that_vanished_is_changed(self, tmp_path):
        photo = _photo(tmp_path / "a.jpg")
        thumb = _thumbnail(tmp_path / "thumb.jpg")
        recorded = _state(photo, thumb)
        os.unlink(photo)
        assert image_util_is_unchanged(photo, recorded) is False


class TestPrepareImageRecordsSkips:
    """Regenerating a thumbnail per file is the cost this avoids."""

    @pytest.fixture
    def thumbnail_dir(self, tmp_path, monkeypatch) -> str:
        target = tmp_path / "thumbs"
        target.mkdir()
        monkeypatch.setattr("app.utils.images.THUMBNAIL_IMAGES_PATH", str(target))
        return str(target)

    @pytest.fixture
    def counted_thumbnails(self, monkeypatch) -> List[str]:
        """Record every file the run actually regenerated a thumbnail for."""
        generated: List[str] = []

        def spy(image_path: str, thumbnail_path: str, *args, **kwargs):
            generated.append(image_path)
            return image_util_generate_thumbnail(
                image_path, thumbnail_path, *args, **kwargs
            )

        monkeypatch.setattr("app.utils.images.image_util_generate_thumbnail", spy)
        return generated

    def test_an_unchanged_file_produces_no_record_and_no_thumbnail(
        self, tmp_path, thumbnail_dir, counted_thumbnails
    ):
        photo = _photo(tmp_path / "a.jpg")
        thumb = _thumbnail(tmp_path / "existing.jpg")
        known = {os.path.normcase(os.path.abspath(photo)): _state(photo, thumb)}

        records = image_util_prepare_image_records(
            [photo], {str(tmp_path): "folder-1"}, known
        )

        assert records == []
        assert counted_thumbnails == []

    def test_a_changed_file_is_still_processed(
        self, tmp_path, thumbnail_dir, counted_thumbnails
    ):
        photo = _photo(tmp_path / "a.jpg")
        thumb = _thumbnail(tmp_path / "existing.jpg")
        known = {
            os.path.normcase(os.path.abspath(photo)): _state(
                photo, thumb, file_size=12345
            )
        }

        records = image_util_prepare_image_records(
            [photo], {str(tmp_path): "folder-1"}, known
        )

        assert len(records) == 1
        assert counted_thumbnails == [photo]

    def test_only_the_changed_file_is_reread(
        self, tmp_path, thumbnail_dir, counted_thumbnails
    ):
        stale = _photo(tmp_path / "stale.jpg", (1, 2, 3))
        fresh = _photo(tmp_path / "fresh.jpg", (4, 5, 6))
        thumb = _thumbnail(tmp_path / "existing.jpg")
        known = {
            os.path.normcase(os.path.abspath(stale)): _state(stale, thumb),
            os.path.normcase(os.path.abspath(fresh)): _state(
                fresh, thumb, file_mtime=0
            ),
        }

        records = image_util_prepare_image_records(
            [stale, fresh], {str(tmp_path): "folder-1"}, known
        )

        assert [record["path"] for record in records] == [fresh]
        assert counted_thumbnails == [fresh]

    def test_without_known_state_every_file_is_processed(
        self, tmp_path, thumbnail_dir, counted_thumbnails
    ):
        """The default has to stay a full reread, since other callers rely on it."""
        photo = _photo(tmp_path / "a.jpg")

        records = image_util_prepare_image_records([photo], {str(tmp_path): "folder-1"})

        assert len(records) == 1
        assert counted_thumbnails == [photo]


class TestSyncStateQuery:
    def test_no_folders_queries_nothing(self, test_db):
        assert db_get_image_sync_state_by_folder_ids([]) == {}

    def test_size_and_mtime_come_back_off_the_metadata_blob(self, folder, tmp_path):
        path = str(tmp_path / "a.jpg")
        db_bulk_insert_images(
            [
                {
                    "id": "img-1",
                    "path": path,
                    "folder_id": folder,
                    "thumbnailPath": "/thumbs/img-1.jpg",
                    "metadata": json.dumps(
                        {"file_size": 4096, "file_mtime": 1700000000}
                    ),
                    "isTagged": False,
                    "isEmbedded": False,
                    "latitude": None,
                    "longitude": None,
                    "captured_at": None,
                }
            ]
        )

        state = db_get_image_sync_state_by_folder_ids([folder])

        assert state[os.path.normcase(os.path.abspath(path))] == {
            "thumbnailPath": "/thumbs/img-1.jpg",
            "file_size": 4096,
            "file_mtime": 1700000000,
            "date_source": None,
        }

    def test_a_non_finite_size_does_not_abort_the_scan(self, folder, tmp_path):
        """JSON reads 1e309 as inf, and int(inf) raises outside the ValueError family."""
        path = str(tmp_path / "a.jpg")
        db_bulk_insert_images(
            [
                {
                    "id": "img-1",
                    "path": path,
                    "folder_id": folder,
                    "thumbnailPath": "/thumbs/img-1.jpg",
                    "metadata": '{"file_size": 1e309, "file_mtime": 1e309}',
                    "isTagged": False,
                    "isEmbedded": False,
                    "latitude": None,
                    "longitude": None,
                    "captured_at": None,
                }
            ]
        )

        recorded = db_get_image_sync_state_by_folder_ids([folder])[
            os.path.normcase(os.path.abspath(path))
        ]

        assert recorded["file_size"] is None
        assert recorded["file_mtime"] is None

    def test_an_unreadable_blob_leaves_the_file_looking_changed(self, folder, tmp_path):
        path = str(tmp_path / "a.jpg")
        db_bulk_insert_images(
            [
                {
                    "id": "img-1",
                    "path": path,
                    "folder_id": folder,
                    "thumbnailPath": "/thumbs/img-1.jpg",
                    "metadata": "not json",
                    "isTagged": False,
                    "isEmbedded": False,
                    "latitude": None,
                    "longitude": None,
                    "captured_at": None,
                }
            ]
        )

        recorded = db_get_image_sync_state_by_folder_ids([folder])[
            os.path.normcase(os.path.abspath(path))
        ]

        assert recorded["file_size"] is None
        assert recorded["file_mtime"] is None
        assert image_util_is_unchanged(path, recorded) is False


class TestRescanningAFolder:
    """The whole point: the second walk over an untouched folder does no work."""

    @pytest.fixture
    def library(self, tmp_path, test_db, monkeypatch):
        photos = tmp_path / "photos"
        photos.mkdir()
        thumbs = tmp_path / "thumbs"
        thumbs.mkdir()
        monkeypatch.setattr("app.utils.images.THUMBNAIL_IMAGES_PATH", str(thumbs))

        for index in range(5):
            _photo(photos / f"p{index}.jpg", (index * 20, 40, 90))

        conn = sqlite3.connect(test_db)
        conn.execute(
            "INSERT INTO folders (folder_id, folder_path, last_modified_time, "
            "AI_Tagging) VALUES (?, ?, 0, 1)",
            ("folder-1", str(photos)),
        )
        conn.commit()
        conn.close()
        return photos

    @pytest.fixture
    def generated(self, monkeypatch) -> List[str]:
        collected: List[str] = []

        def spy(image_path: str, thumbnail_path: str, *args, **kwargs):
            collected.append(image_path)
            return image_util_generate_thumbnail(
                image_path, thumbnail_path, *args, **kwargs
            )

        monkeypatch.setattr("app.utils.images.image_util_generate_thumbnail", spy)
        return collected

    def test_second_scan_of_an_untouched_folder_regenerates_nothing(
        self, library, generated
    ):
        folder_data = [(str(library), "folder-1", False)]

        assert image_util_process_folder_images(folder_data) is True
        assert len(generated) == 5

        generated.clear()
        assert image_util_process_folder_images(folder_data) is True
        assert generated == []

    def test_only_a_touched_file_is_reread_on_rescan(self, library, generated):
        folder_data = [(str(library), "folder-1", False)]
        image_util_process_folder_images(folder_data)

        touched = library / "p3.jpg"
        os.utime(touched, (0, 0))

        generated.clear()
        image_util_process_folder_images(folder_data)

        assert generated == [str(touched)]

    def test_rescanning_does_not_churn_image_ids(self, library, generated, test_db):
        """A new id per scan would cascade every face, tag, and album row away."""
        folder_data = [(str(library), "folder-1", False)]
        image_util_process_folder_images(folder_data)

        conn = sqlite3.connect(test_db)
        before = dict(conn.execute("SELECT path, id FROM images").fetchall())
        conn.close()

        image_util_process_folder_images(folder_data)

        conn = sqlite3.connect(test_db)
        after = dict(conn.execute("SELECT path, id FROM images").fetchall())
        conn.close()

        assert before == after

    def test_a_sidecar_copied_in_after_the_photo_is_read(
        self, library: Path, test_db: str
    ) -> None:
        folder_data = [(str(library), "folder-1", False)]
        image_util_process_folder_images(folder_data)
        (library / "p2.jpg.supplemental-metadata.json").write_text(
            '{"photoTakenTime": {"timestamp": "1600000000"}}'
        )
        image_util_process_folder_images(folder_data)

        conn = sqlite3.connect(test_db)
        (metadata,) = conn.execute(
            "SELECT metadata FROM images WHERE path = ?", (str(library / "p2.jpg"),)
        ).fetchone()
        conn.close()
        assert json.loads(metadata)["date_source"] == "sidecar"

    def test_a_renamed_photo_keeps_its_row(self, library, generated, test_db):
        """Delete-and-reimport would cascade its faces, tags and album rows away."""
        folder_data = [(str(library), "folder-1", False)]
        image_util_process_folder_images(folder_data)
        image_id = _image_id(test_db, library / "p1.jpg")
        db_toggle_image_favourite_status(image_id)

        renamed = library / "beach.jpg"
        os.rename(library / "p1.jpg", renamed)
        assert image_util_process_folder_images(folder_data) is True

        image = db_get_image_by_id(image_id)
        assert image is not None, "the renamed photo was deleted and re-imported"
        assert image["path"] == str(renamed)
        assert image["isFavourite"] is True
        # The thumbnail made while reading the new path is not left behind.
        assert len(os.listdir(library.parent / "thumbs")) == 5

    def test_a_photo_moved_to_another_folder_keeps_its_row(
        self, library, generated, test_db
    ):
        other = library.parent / "other"
        other.mkdir()
        conn = sqlite3.connect(test_db)
        conn.execute(
            "INSERT INTO folders (folder_id, folder_path, last_modified_time, "
            "AI_Tagging) VALUES (?, ?, 0, 1)",
            ("folder-2", str(other)),
        )
        conn.commit()
        conn.close()
        image_util_process_folder_images([(str(library), "folder-1", False)])
        image_id = _image_id(test_db, library / "p2.jpg")

        shutil.move(str(library / "p2.jpg"), str(other / "p2.jpg"))
        # The watcher syncs the folder that gained the photo before the one
        # that lost it.
        image_util_process_folder_images([(str(other), "folder-2", False)])
        image_util_process_folder_images([(str(library), "folder-1", False)])

        image = db_get_image_by_id(image_id)
        assert image is not None, "the moved photo was deleted and re-imported"
        assert image["path"] == str(other / "p2.jpg")
        assert image["folder_id"] == "folder-2"

    def test_a_different_photo_does_not_take_over_a_deleted_ones_row(
        self, library, generated, test_db
    ):
        folder_data = [(str(library), "folder-1", False)]
        image_util_process_folder_images(folder_data)
        deleted = library / "p4.jpg"
        image_id = _image_id(test_db, deleted)
        stats = os.stat(deleted)

        os.remove(deleted)
        # Same size and mtime, different picture: padded past the JPEG end
        # marker, which decoders ignore.
        replacement = library / "new.jpg"
        for red in range(0, 256, 15):
            _photo(replacement, (red, 255 - red, 7))
            if os.path.getsize(replacement) <= stats.st_size:
                break
        padding = stats.st_size - os.path.getsize(replacement)
        assert padding >= 0
        with open(replacement, "ab") as f:
            f.write(b"\0" * padding)
        os.utime(replacement, (stats.st_atime, stats.st_mtime))
        assert os.path.getsize(replacement) == stats.st_size
        assert image_util_process_folder_images(folder_data) is True

        assert db_get_image_by_id(image_id) is None
        assert _image_id(test_db, replacement) != image_id


class TestRelocateImages:
    def test_a_row_deleted_since_the_lookup_fails_the_relocation(
        self, folder, tmp_path
    ):
        moved = db_relocate_images(
            [
                {
                    "id": "gone",
                    "path": str(tmp_path / "a.jpg"),
                    "folder_id": folder,
                    "metadata": "{}",
                    "latitude": None,
                    "longitude": None,
                    "captured_at": None,
                }
            ]
        )
        assert moved is False

    def test_relocation_stores_the_newly_read_date_and_location(
        self, folder: str, test_db: str, tmp_path: Path
    ) -> None:
        old_path = str(tmp_path / "a.jpg")
        record: ImageRecord = {
            "id": "img-1",
            "path": old_path,
            "folder_id": folder,
            "thumbnailPath": str(tmp_path / "a_thumbnail.jpg"),
            "metadata": "{}",
            "isTagged": True,
            "isEmbedded": False,
            "latitude": None,
            "longitude": None,
            "captured_at": None,
        }
        db_bulk_insert_images([record])

        # A Takeout sidecar found next to the new path gives a date and place
        moved: ImageRecord = {
            **record,
            "path": str(tmp_path / "b.jpg"),
            "latitude": 15.5,
            "longitude": 73.8,
            "captured_at": "2020-09-13T12:26:40",
        }
        assert db_relocate_images([moved]) is True

        conn = sqlite3.connect(test_db)
        row = conn.execute(
            "SELECT path, latitude, longitude, captured_at, isTagged FROM images "
            "WHERE id = 'img-1'"
        ).fetchone()
        conn.close()
        assert row == (moved["path"], 15.5, 73.8, "2020-09-13T12:26:40", 1)


class TestExtractMetadataRecordsMtime:
    def test_mtime_is_recorded_in_whole_seconds(self, tmp_path):
        photo = _photo(tmp_path / "a.jpg")
        metadata = image_util_extract_metadata(photo)
        assert metadata["file_mtime"] == int(os.stat(photo).st_mtime)

    def test_a_missing_file_records_no_usable_mtime(self, tmp_path):
        metadata = image_util_extract_metadata(str(tmp_path / "gone.jpg"))
        assert metadata["file_mtime"] == 0
