import os
import sqlite3
import tempfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.database.images import db_bulk_insert_images, db_create_images_table
from app.database.videos import db_bulk_insert_videos, db_create_videos_table
from app.routes.storage import router as storage_router


@pytest.fixture(scope="function")
def storage_env(monkeypatch, tmp_path):
    """Point the DB and every storage folder at fresh temp locations, and seed
    the images/videos tables so the library sizing has records to read."""
    db_fd, db_path = tempfile.mkstemp()
    os.close(db_fd)

    thumbnails = tmp_path / "thumbnails"
    video_frames = tmp_path / "video_frames"
    models = tmp_path / "models"
    for d in (thumbnails, video_frames, models):
        d.mkdir()

    # DB path for every module that opens the database.
    for target in (
        "app.config.settings.DATABASE_PATH",
        "app.database.images.DATABASE_PATH",
        "app.database.videos.DATABASE_PATH",
        "app.database.folders.DATABASE_PATH",
        "app.database.yolo_mapping.DATABASE_PATH",
        "app.utils.storage.DATABASE_PATH",
    ):
        monkeypatch.setattr(target, db_path)

    # Storage folders, patched where storage/util modules read them.
    monkeypatch.setattr("app.utils.storage.THUMBNAIL_IMAGES_PATH", str(thumbnails))
    monkeypatch.setattr("app.utils.storage.VIDEO_FRAMES_PATH", str(video_frames))
    monkeypatch.setattr("app.utils.storage.MODEL_EXPORTS_PATH", str(models))
    # The frame purge reads VIDEO_FRAMES_PATH from the videos util module.
    monkeypatch.setattr("app.utils.videos.VIDEO_FRAMES_PATH", str(video_frames))

    from app.database.folders import db_create_folders_table
    from app.database.semantic_labels import db_create_semantic_labels_table
    from app.database.video_frames import db_create_video_frames_tables
    from app.database.yolo_mapping import db_create_YOLO_classes_table

    # Order matters: FK/view dependencies. db_get_all_images/videos LEFT JOIN
    # the display views, so those must exist or the query errors to [].
    db_create_YOLO_classes_table()  # mappings (tag names)
    db_create_folders_table()  # folders (FK target)
    db_create_images_table()  # images + image_classes
    db_create_semantic_labels_table()  # image_classes_display view
    db_create_videos_table()
    db_create_video_frames_tables()  # video_classes_display view

    # A folder row to satisfy the media folder_id foreign keys.
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO folders (folder_id, folder_path, last_modified_time) "
        "VALUES (?, ?, 0)",
        ("f1", os.path.abspath("storage-test-folder")),
    )
    conn.commit()
    conn.close()

    env = {
        "db_path": db_path,
        "thumbnails": thumbnails,
        "video_frames": video_frames,
        "models": models,
        "tmp_path": tmp_path,
    }
    yield env

    os.unlink(db_path)


def _write_file(path, size):
    with open(path, "wb") as f:
        f.write(b"\0" * size)


def _image_record(image_id, path):
    return {
        "id": image_id,
        "path": path,
        "folder_id": "f1",
        "thumbnailPath": None,
        "metadata": "{}",
        "isTagged": False,
        "isEmbedded": False,
        "latitude": None,
        "longitude": None,
        "captured_at": None,
    }


def _video_record(video_id, path):
    return {
        "id": video_id,
        "path": path,
        "folder_id": "f1",
        "thumbnailPath": None,
        "metadata": "{}",
        "isTagged": False,
        "captured_at": None,
    }


def _client():
    app = FastAPI()
    app.include_router(storage_router, prefix="/storage")
    return TestClient(app)


class TestStorageStats:
    def test_library_sizes_split_photos_and_videos(self, storage_env):
        from app.utils.storage import storage_util_get_stats

        photo = storage_env["tmp_path"] / "a.jpg"
        video = storage_env["tmp_path"] / "b.mp4"
        _write_file(photo, 1000)
        _write_file(video, 2500)
        db_bulk_insert_images([_image_record("img-1", str(photo))])
        db_bulk_insert_videos([_video_record("vid-1", str(video))])

        stats = storage_util_get_stats()

        assert stats["library"]["photos"] == {"bytes": 1000, "count": 1}
        assert stats["library"]["videos"] == {"bytes": 2500, "count": 1}

    def test_cache_walks_thumbnail_and_frame_folders(self, storage_env):
        from app.utils.storage import storage_util_get_stats

        _write_file(storage_env["thumbnails"] / "t1.webp", 300)
        _write_file(storage_env["thumbnails"] / "t2.webp", 200)
        _write_file(storage_env["video_frames"] / "f1.jpg", 150)

        stats = storage_util_get_stats()

        assert stats["cache"]["thumbnails"] == {"bytes": 500, "count": 2}
        assert stats["cache"]["video_frames"] == {"bytes": 150, "count": 1}
        assert stats["cache"]["total_bytes"] == 650

    def test_missing_file_is_skipped_not_fatal(self, storage_env):
        from app.utils.storage import storage_util_get_stats

        db_bulk_insert_images([_image_record("img-1", "/does/not/exist.jpg")])

        stats = storage_util_get_stats()

        # The nonexistent path contributes nothing but does not raise.
        assert stats["library"]["photos"] == {"bytes": 0, "count": 0}

    def test_stats_endpoint_returns_envelope(self, storage_env):
        resp = _client().get("/storage/stats")
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert "library" in body["data"]
        assert "cache" in body["data"]


class TestClearCache:
    def test_clear_removes_cache_and_reports_bytes(self, storage_env):
        from app.utils.storage import storage_util_clear_cache

        _write_file(storage_env["thumbnails"] / "t1.webp", 400)
        _write_file(storage_env["video_frames"] / "f1.jpg", 100)

        reclaimed, ok = storage_util_clear_cache()

        assert reclaimed == 500
        assert ok is True
        assert not storage_env["thumbnails"].exists()
        assert not storage_env["video_frames"].exists()

    def test_clear_leaves_models_untouched(self, storage_env):
        from app.utils.storage import storage_util_clear_cache

        model_file = storage_env["models"] / "YOLO.onnx"
        _write_file(model_file, 999)
        _write_file(storage_env["thumbnails"] / "t1.webp", 100)

        storage_util_clear_cache()

        assert model_file.exists()

    def test_clear_reports_failure_when_purge_fails(self, storage_env, monkeypatch):
        # If rmtree fails, clear must report ok=False, not a false success.
        from app.utils import storage as storage_mod

        _write_file(storage_env["thumbnails"] / "t1.webp", 100)

        def boom(path):
            raise OSError("permission denied")

        monkeypatch.setattr(storage_mod.shutil, "rmtree", boom)

        reclaimed, ok = storage_mod.storage_util_clear_cache()

        assert ok is False

    def test_clear_cache_endpoint_returns_envelope(self, storage_env, monkeypatch):
        # Don't spawn the real regeneration thread in a unit test; it would race
        # the fixture's temp-DB teardown. Regeneration has its own tests below.
        monkeypatch.setattr(
            "app.routes.storage.storage_util_regenerate_thumbnails",
            lambda: (0, 0),
        )
        _write_file(storage_env["thumbnails"] / "t1.webp", 100)
        resp = _client().post("/storage/clear-cache")
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert body["data"]["reclaimed_bytes"] >= 100
        assert body["data"]["regenerating"] is True

    def test_clear_cache_endpoint_reports_failure(self, storage_env, monkeypatch):
        from app.utils import storage as storage_mod

        _write_file(storage_env["thumbnails"] / "t1.webp", 100)

        def boom(path):
            raise OSError("permission denied")

        monkeypatch.setattr(storage_mod.shutil, "rmtree", boom)

        resp = _client().post("/storage/clear-cache")
        assert resp.status_code == 500


class TestRegenerateThumbnails:
    def test_regenerates_from_indexed_records(self, storage_env):
        from app.utils.storage import storage_util_regenerate_thumbnails

        # A real image on disk, indexed with a target thumbnail path.
        from PIL import Image

        src = storage_env["tmp_path"] / "real.jpg"
        Image.new("RGB", (32, 32), "red").save(src)
        thumb = storage_env["thumbnails"] / "real_thumb.jpg"
        db_bulk_insert_images([_image_record("img-1", str(src))])
        # Point the record's thumbnailPath at our target.
        import sqlite3

        conn = sqlite3.connect(storage_env["db_path"])
        conn.execute(
            "UPDATE images SET thumbnailPath = ? WHERE id = ?",
            (str(thumb), "img-1"),
        )
        conn.commit()
        conn.close()

        # Clear the thumbnail folder, then regenerate.
        import shutil as _shutil

        _shutil.rmtree(storage_env["thumbnails"])

        regenerated, failed = storage_util_regenerate_thumbnails()

        assert regenerated == 1
        assert failed == 0
        assert thumb.exists()

    def test_missing_source_is_skipped(self, storage_env):
        from app.utils.storage import storage_util_regenerate_thumbnails

        db_bulk_insert_images([_image_record("img-1", "/does/not/exist.jpg")])

        regenerated, failed = storage_util_regenerate_thumbnails()

        # Nonexistent source is skipped, not counted as a failure.
        assert regenerated == 0
        assert failed == 0
