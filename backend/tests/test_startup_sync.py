import os
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator, List, Tuple
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.database.folders import (
    INDEXING_INTERRUPTED,
    FolderMap,
    db_create_folders_table,
    db_delete_folder,
    db_get_all_folder_details,
    db_get_all_folder_ids,
    db_get_folder_ids_by_paths,
    db_update_folder_indexing_status,
    db_update_folder_modified_time,
    db_update_parent_ids_for_subtree,
)
from app.database.images import db_create_images_table, db_get_images_by_folder_ids
from app.database.videos import db_create_videos_table, db_get_videos_by_folder_ids
from app.database.yolo_mapping import db_create_YOLO_classes_table
from app.routes.folders import post_folder_add_sequence, post_startup_sync_sequence
from app.utils.folder_sync import folder_util_sync_tracked_folders
from app.utils.folders import (
    folder_util_add_folder_tree,
    folder_util_add_multiple_folder_trees,
)
from main import app


@pytest.fixture
def library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[SimpleNamespace]:
    """A library with one imported folder: photo.jpg and Old/old.jpg."""
    db_path = str(tmp_path / "test.db")
    for module in ("folders", "images", "videos", "yolo_mapping"):
        monkeypatch.setattr(f"app.database.{module}.DATABASE_PATH", db_path)
    db_create_YOLO_classes_table()
    db_create_folders_table()
    db_create_images_table()
    db_create_videos_table()
    monkeypatch.setattr("app.utils.images.THUMBNAIL_IMAGES_PATH", str(tmp_path / "t"))
    monkeypatch.setattr("app.utils.videos.THUMBNAIL_IMAGES_PATH", str(tmp_path / "t"))
    root = tmp_path / "Photos"
    (root / "Old").mkdir(parents=True)
    _save_photo(root / "photo.jpg")
    _save_photo(root / "Old" / "old.jpg")

    root_id, folder_map = folder_util_add_folder_tree(str(root))
    db_update_parent_ids_for_subtree(str(root), folder_map)
    with (
        patch(
            "app.routes.folders.API_util_restart_sync_microservice_watcher"
        ) as watcher,
        patch("app.routes.folders._curate_memories"),
        patch("app.routes.folders.post_AI_tagging_enabled_sequence") as tagging,
    ):
        assert post_folder_add_sequence(str(root), root_id)
        watcher.reset_mock()
        yield SimpleNamespace(
            root=root, root_id=root_id, tagging=tagging, watcher=watcher
        )


@pytest.fixture
def external(library: SimpleNamespace) -> Path:
    """A drive mounted inside the library: disk.jpg and Trip/trip.jpg."""
    drive: Path = library.root / "external"
    (drive / "Trip").mkdir(parents=True)
    _save_photo(drive / "disk.jpg")
    _save_photo(drive / "Trip" / "trip.jpg")
    os.utime(library.root, (0, 0))  # stored times are whole seconds
    assert post_startup_sync_sequence()
    return drive


def _save_photo(path: Path) -> None:
    Image.new("RGB", (8, 8)).save(path)


def _photo_names() -> set[str]:
    images = db_get_images_by_folder_ids(db_get_all_folder_ids())
    return {os.path.basename(path) for _, path, _ in images}


class TestStartupSync:
    """What changed on disk while the app was closed is picked up at startup."""

    def test_added_and_deleted_photos(self, library: SimpleNamespace) -> None:
        _save_photo(library.root / "new.jpg")
        (library.root / "photo.jpg").unlink()

        assert post_startup_sync_sequence()

        assert _photo_names() == {"new.jpg", "old.jpg"}
        library.tagging.assert_called_once()

    def test_an_unplugged_drive_keeps_its_photos(
        self, library: SimpleNamespace, tmp_path: Path
    ) -> None:
        library.root.rename(tmp_path / "unplugged")
        assert post_startup_sync_sequence()
        assert _photo_names() == {"photo.jpg", "old.jpg"}

        # On some systems the mount point stays behind as an empty folder.
        library.root.mkdir()
        assert post_startup_sync_sequence()
        assert _photo_names() == {"photo.jpg", "old.jpg"}

    def test_a_folder_that_cannot_be_read_keeps_its_photos(
        self, library: SimpleNamespace
    ) -> None:
        with patch("app.utils.folder_sync.os.listdir", side_effect=PermissionError):
            assert post_startup_sync_sequence()

        assert _photo_names() == {"photo.jpg", "old.jpg"}

    def test_an_interrupted_import_is_left_alone(
        self, library: SimpleNamespace
    ) -> None:
        db_update_folder_indexing_status(library.root_id, INDEXING_INTERRUPTED)
        _save_photo(library.root / "new.jpg")
        # Restarting that import covers its subfolders too, finished or not.
        _save_photo(library.root / "Old" / "new-in-subfolder.jpg")

        assert post_startup_sync_sequence()

        assert _photo_names() == {"photo.jpg", "old.jpg"}

    def test_a_deleted_subfolder(self, library: SimpleNamespace) -> None:
        folder_ids = set(db_get_all_folder_ids())
        shutil.rmtree(library.root / "Old")

        assert post_startup_sync_sequence()

        # The sync service removes it, after checking that its drive is connected.
        assert _photo_names() == {"photo.jpg", "old.jpg"}
        assert set(db_get_all_folder_ids()) == folder_ids

    def test_an_unmounted_drive_in_a_subfolder_keeps_its_photos(
        self, library: SimpleNamespace, external: Path, tmp_path: Path
    ) -> None:
        folder_ids = set(db_get_all_folder_ids())
        external.rename(tmp_path / "unmounted")

        assert post_startup_sync_sequence()

        assert _photo_names() == {"photo.jpg", "old.jpg", "disk.jpg", "trip.jpg"}
        assert set(db_get_all_folder_ids()) == folder_ids

    def test_an_empty_mount_point_in_a_subfolder_keeps_its_photos(
        self, library: SimpleNamespace, external: Path, tmp_path: Path
    ) -> None:
        folder_ids = set(db_get_all_folder_ids())
        external.rename(tmp_path / "unmounted")
        external.mkdir()

        assert post_startup_sync_sequence()

        assert _photo_names() == {"photo.jpg", "old.jpg", "disk.jpg", "trip.jpg"}
        assert set(db_get_all_folder_ids()) == folder_ids

    def test_an_added_subfolder(self, library: SimpleNamespace) -> None:
        (library.root / "Trip" / "Day 1").mkdir(parents=True)
        _save_photo(library.root / "Trip" / "Day 1" / "trip.jpg")
        os.utime(library.root, (0, 0))  # stored times are whole seconds

        assert post_startup_sync_sequence()

        assert _photo_names() == {"photo.jpg", "old.jpg", "trip.jpg"}

    def test_a_removed_subfolder_does_not_return(
        self, library: SimpleNamespace
    ) -> None:
        # The folder last changed while the app was open, and was synced then.
        os.utime(library.root, (0, 0))
        db_update_folder_modified_time(library.root_id, 0)
        db_delete_folder(str(library.root / "Old"))

        assert post_startup_sync_sequence()

        assert _photo_names() == {"photo.jpg"}

    def test_nothing_changed_starts_no_ai_pass(self, library: SimpleNamespace) -> None:
        assert post_startup_sync_sequence()

        library.tagging.assert_not_called()

    def test_runs_when_the_app_starts(self) -> None:
        with patch("main.ProcessPoolExecutor") as pool, TestClient(app):
            submitted = [call.args[0] for call in pool.return_value.submit.mock_calls]

        assert post_startup_sync_sequence in submitted

    def test_a_folder_that_cannot_be_entered_keeps_its_photos(
        self, library: SimpleNamespace
    ) -> None:
        # Read without traversal access: the names are listed, but none exists.
        with (
            patch("app.utils.folder_sync.os.access", return_value=False),
            patch("app.utils.folder_sync.os.path.lexists", return_value=False),
        ):
            assert post_startup_sync_sequence()

        assert _photo_names() == {"photo.jpg", "old.jpg"}

    def test_a_drive_unplugged_during_the_scan_keeps_its_media(
        self, library: SimpleNamespace, tmp_path: Path
    ) -> None:
        (library.root / "clip.mp4").write_bytes(b"not decoded here")
        assert post_startup_sync_sequence()

        def unplug_after_the_check() -> List[Tuple[str, str, bool]]:
            folder_data = folder_util_sync_tracked_folders()
            library.root.rename(tmp_path / "unplugged")
            return folder_data

        with patch(
            "app.routes.folders.folder_util_sync_tracked_folders",
            side_effect=unplug_after_the_check,
        ):
            post_startup_sync_sequence()

        assert _photo_names() == {"photo.jpg", "old.jpg"}
        assert len(db_get_videos_by_folder_ids([library.root_id])) == 1

    def test_two_syncs_adding_the_same_folder(self, library: SimpleNamespace) -> None:
        trip = library.root / "Trip"
        (trip / "Day 1").mkdir(parents=True)
        _save_photo(trip / "Day 1" / "trip.jpg")
        os.utime(library.root, (0, 0))

        def add_second(**kwargs: Any) -> Tuple[str, FolderMap]:
            # The other sync stored the same folders, but has not linked them yet.
            folder_util_add_folder_tree(**kwargs)
            return folder_util_add_folder_tree(**kwargs)

        with patch(
            "app.utils.folders.folder_util_add_folder_tree", side_effect=add_second
        ):
            assert post_startup_sync_sequence()

        folders = {row[1]: row for row in db_get_all_folder_details()}
        assert folders[str(trip)][2] == library.root_id
        assert folders[str(trip / "Day 1")][2] == folders[str(trip)][0]
        assert _photo_names() == {"photo.jpg", "old.jpg", "trip.jpg"}

    def test_a_large_new_folder_is_looked_up_in_chunks(
        self, library: SimpleNamespace
    ) -> None:
        (library.root / "Trip" / "Day 1").mkdir(parents=True)
        _save_photo(library.root / "Trip" / "Day 1" / "trip.jpg")
        os.utime(library.root, (0, 0))

        with (
            patch("app.utils.folders.SQLITE_ID_CHUNK", 1),
            patch(
                "app.utils.folders.db_get_folder_ids_by_paths",
                wraps=db_get_folder_ids_by_paths,
            ) as lookup,
        ):
            assert post_startup_sync_sequence()

        assert [len(call.args[0]) for call in lookup.call_args_list] == [1, 1]
        assert _photo_names() == {"photo.jpg", "old.jpg", "trip.jpg"}

    def test_a_subfolder_created_during_the_sync(
        self, library: SimpleNamespace
    ) -> None:
        (library.root / "Trip").mkdir()
        os.utime(library.root, (0, 0))

        def create_another(
            new_folders: set[str], parent_id: str
        ) -> Tuple[int, List[Tuple[str, str]]]:
            (library.root / "Late").mkdir()
            _save_photo(library.root / "Late" / "late.jpg")
            os.utime(library.root, (10, 10))
            return folder_util_add_multiple_folder_trees(new_folders, parent_id)

        with patch(
            "app.utils.folder_sync.folder_util_add_multiple_folder_trees",
            side_effect=create_another,
        ):
            assert post_startup_sync_sequence()
        assert post_startup_sync_sequence()

        assert _photo_names() == {"photo.jpg", "old.jpg", "late.jpg"}

    def test_a_subfolder_that_failed_to_import_is_tried_again(
        self, library: SimpleNamespace
    ) -> None:
        (library.root / "Trip").mkdir()
        _save_photo(library.root / "Trip" / "trip.jpg")
        os.utime(library.root, (0, 0))

        with patch(
            "app.utils.folders.db_insert_folders_batch",
            side_effect=sqlite3.OperationalError("database is locked"),
        ):
            assert post_startup_sync_sequence()
        assert _photo_names() == {"photo.jpg", "old.jpg"}

        assert post_startup_sync_sequence()
        assert _photo_names() == {"photo.jpg", "old.jpg", "trip.jpg"}

    def test_an_empty_new_subfolder_only_restarts_the_watcher(
        self, library: SimpleNamespace
    ) -> None:
        (library.root / "Trip").mkdir()
        os.utime(library.root, (0, 0))

        assert post_startup_sync_sequence()

        library.watcher.assert_called_once()
        library.tagging.assert_not_called()

    @pytest.mark.parametrize("kind", ["image", "video"])
    def test_a_failed_scan_is_reported(
        self, library: SimpleNamespace, kind: str
    ) -> None:
        with patch(
            f"app.routes.folders.{kind}_util_process_folder_{kind}s",
            return_value=False,
        ):
            assert not post_startup_sync_sequence()
