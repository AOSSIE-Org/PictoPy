# ruff: noqa: E402 -- app imports must follow the database guard below.
import pytest
import os
import sqlite3
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlsplit
from urllib.request import url2pathname

from platformdirs import user_data_dir

# settings.py picks the database once, at import, and only this flag points it
# away from the user's live library. Set before any app import so a local run
# can never migrate or write to it.
os.environ["GITHUB_ACTIONS"] = "true"

_LIVE_LIBRARY_DIR = Path(user_data_dir("PictoPy")).resolve()
_sqlite_connect = sqlite3.connect


def _connect_outside_live_library(
    database: Any, *args: Any, **kwargs: Any
) -> sqlite3.Connection:
    # Checked on every connect, before SQLite creates or opens the file, so no
    # test can reach the live library whatever ran before it.
    target = os.fsdecode(database)
    if kwargs.get("uri") or (len(args) > 6 and args[6]):
        target = url2pathname(urlsplit(target).path)
    if target not in ("", ":memory:") and Path(target).resolve().is_relative_to(
        _LIVE_LIBRARY_DIR
    ):
        raise RuntimeError(
            f"refusing to open {target}: it is inside the live PictoPy library"
        )
    return _sqlite_connect(database, *args, **kwargs)


sqlite3.connect = _connect_outside_live_library  # type: ignore[assignment]

from app.config import settings

# If anything imported settings before this file, the flag came too late.
assert (
    os.path.basename(settings.DATABASE_PATH) == "test_db.sqlite3"
), f"refusing to run tests against {settings.DATABASE_PATH}"

# Import database table creation functions
from app.database.faces import db_create_faces_table
from app.database.images import db_create_images_table
from app.database.videos import db_create_videos_table
from app.database.face_clusters import db_create_clusters_table
from app.database.yolo_mapping import db_create_YOLO_classes_table
from app.database.albums import db_create_albums_table, db_create_album_images_table
from app.database.folders import db_create_folders_table
from app.database.metadata import db_create_metadata_table
from app.database.semantic_labels import db_create_semantic_labels_table
from app.database.image_embeddings import db_create_image_embeddings_table
from app.database.video_frames import db_create_video_frames_tables
from app.database.memories import db_create_memories_table
from app.database.xmp_export_state import db_create_image_xmp_state_table


@pytest.fixture(scope="session", autouse=True)
def setup_before_all_tests():
    print("\n=== Running manual setup fixture ===")

    # Create all database tables in the same order as main.py
    print("Creating database tables...")
    try:
        db_create_YOLO_classes_table()
        db_create_clusters_table()  # Create clusters table first since faces references it
        db_create_faces_table()
        db_create_folders_table()
        db_create_albums_table()
        db_create_album_images_table()
        db_create_images_table()
        db_create_videos_table()
        db_create_semantic_labels_table()
        db_create_image_embeddings_table()
        db_create_video_frames_tables()
        db_create_metadata_table()
        db_create_memories_table()  # References images(id) and videos(id)
        db_create_image_xmp_state_table()  # Triggers watch the tables above
        print("All database tables created successfully")
    except Exception as e:
        print(f"Error creating database tables: {e}")
        raise

    yield  # This is where the tests run

    # Teardown code runs after all tests
    print("\n=== Running cleanup after all tests ===")


@pytest.fixture(autouse=True)
def clear_face_detection_cache() -> Iterator[None]:
    """A cached detection must never leak from one test into the next."""
    from app.utils.faceSearch import clear_detection_cache

    clear_detection_cache()
    yield
    clear_detection_cache()
