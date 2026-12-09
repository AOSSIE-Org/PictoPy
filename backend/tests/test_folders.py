import json
import sqlite3
import threading
import uuid
from typing import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock
import tempfile
import os
import shutil
from concurrent.futures import Future, ProcessPoolExecutor
from pathlib import Path


from app.routes.folders import router as folders_router
from app.routes.folders import _curate_memories, _sync_folder_lock

from app.database.folders import (
    db_create_folders_table,
    db_disable_ai_tagging_batch,
    db_enable_ai_tagging_batch,
    db_update_ai_tagging_batch,
    db_get_folder_ids_by_path_prefix,
    db_get_folder_ids_by_paths,
    db_get_all_folder_details,
    db_get_direct_child_folders,
    db_get_folder_path_from_id,
    db_insert_folders_batch,
    db_insert_folder,
    db_get_folder_id_from_path,
    db_delete_folder,
    db_update_parent_ids_for_subtree,
    db_folder_exists,
    db_delete_folders_batch,
    db_get_all_folder_ids,
    db_get_all_folders,
    db_find_parent_folder_id,
)
from app.database.albums import (
    db_add_images_to_album,
    db_create_album_images_table,
    db_create_albums_table,
    db_get_album_images,
    db_insert_album,
)
from app.database.images import (
    db_bulk_insert_images,
    db_create_images_table,
    db_exclude_image_paths,
    db_get_image_by_id,
    db_toggle_image_favourite_status,
)
from app.database.videos import db_create_videos_table
from app.database.yolo_mapping import db_create_YOLO_classes_table

# ##############################
# Pytest Fixtures
# ##############################


@pytest.fixture(scope="function")
def test_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Point the folder DB modules at a fresh tempfile database."""
    db_fd, db_path = tempfile.mkstemp()
    os.close(db_fd)
    try:
        monkeypatch.setattr("app.config.settings.DATABASE_PATH", db_path)
        monkeypatch.setattr("app.database.folders.DATABASE_PATH", db_path)
        monkeypatch.setattr("app.database.images.DATABASE_PATH", db_path)
        monkeypatch.setattr("app.database.videos.DATABASE_PATH", db_path)
        monkeypatch.setattr("app.database.yolo_mapping.DATABASE_PATH", db_path)

        # The real schema, since a hand-written CREATE drifts (column order, ON DELETE CASCADE)
        # and the FK chain folders <- images <- image_classes -> mappings must resolve.
        db_create_YOLO_classes_table()
        db_create_folders_table()
        db_create_images_table()  # db_get_all_folder_details LEFT JOINs it
        db_create_videos_table()  # db_get_all_folder_details LEFT JOINs it too

        yield db_path
    finally:
        os.unlink(db_path)


@pytest.fixture
def temp_folder_structure():
    """Create a temporary folder structure for testing."""
    temp_dir = tempfile.mkdtemp()

    folders = {
        "root": temp_dir,
        "photos": os.path.join(temp_dir, "photos"),
        "photos_2023": os.path.join(temp_dir, "photos", "2023"),
        "photos_2024": os.path.join(temp_dir, "photos", "2024"),
        "documents": os.path.join(temp_dir, "documents"),
    }

    for folder_path in folders.values():
        if folder_path != temp_dir:  # root already exists
            os.makedirs(folder_path, exist_ok=True)

    for folder_path in folders.values():
        dummy_file = os.path.join(folder_path, "dummy.txt")
        with open(dummy_file, "w") as f:
            f.write("test content")

    yield folders

    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def app_with_state(test_db):
    """Create FastAPI app instance with mocked state for testing."""
    app = FastAPI()
    app.include_router(folders_router, prefix="/folders")

    # Mock the executor state
    app.state.executor = MagicMock(spec=ProcessPoolExecutor)
    app.state.indexing_executor = MagicMock(spec=ProcessPoolExecutor)

    return app


@pytest.fixture
def client(app_with_state):
    """Create test client."""
    return TestClient(app_with_state)


@pytest.fixture
def sample_add_folder_request():
    """Sample add folder request data."""
    return {
        "folder_path": "/test/folder/path",
        "parent_folder_id": None,
        "taggingCompleted": False,
    }


@pytest.fixture
def sample_folder_details():
    """Sample folder details data."""
    return [
        (
            "folder-id-1",
            "/home/user/photos",
            None,
            1693526400,  # timestamp
            True,  # AI_Tagging
            False,  # taggingCompleted
            "completed",  # indexing_status
            0,  # image_count
            7,  # video_count -- a video-only folder is not "empty"
        ),
        (
            "folder-id-2",
            "/home/user/documents",
            None,
            1693526500,
            False,
            True,
            "completed",
            25,
            0,
        ),
    ]


# ##############################
# Test Classes
# ##############################


class TestFoldersAPI:
    """Test class for Folders API endpoints."""

    # ============================================================================
    # POST /folders/add-folder - Add Folder Tests
    # ============================================================================

    @patch("app.routes.folders.folder_util_add_folder_tree")
    @patch("app.routes.folders.db_update_parent_ids_for_subtree")
    @patch("app.routes.folders.db_find_parent_folder_id")
    @patch("app.routes.folders.db_folder_exists")
    def test_add_folder_success(
        self,
        mock_folder_exists,
        mock_find_parent,
        mock_update_parent_ids,
        mock_add_folder_tree,
        client,
        temp_folder_structure,
    ):
        """Test successfully adding a folder."""
        mock_folder_exists.return_value = False
        mock_find_parent.return_value = None
        mock_add_folder_tree.return_value = ("test-folder-id-123", {})
        mock_update_parent_ids.return_value = None

        folder_path = temp_folder_structure["photos"]
        request_data = {
            "folder_path": folder_path,
            "parent_folder_id": None,
            "taggingCompleted": False,
        }

        response = client.post("/folders/add-folder", json=request_data)

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "Successfully added folder tree" in data["message"]
        assert data["data"]["folder_id"] == "test-folder-id-123"
        assert data["data"]["folder_path"] == folder_path

        # Verify mocks were called correctly
        mock_folder_exists.assert_called_once_with(folder_path)
        mock_add_folder_tree.assert_called_once()

    @patch("app.routes.folders.db_folder_exists")
    def test_add_folder_already_exists(
        self, mock_folder_exists, client, temp_folder_structure
    ):
        """Test adding folder that already exists in database."""
        mock_folder_exists.return_value = True

        folder_path = temp_folder_structure["photos"]
        request_data = {
            "folder_path": folder_path,
            "parent_folder_id": None,
            "taggingCompleted": False,
        }

        response = client.post("/folders/add-folder", json=request_data)

        assert response.status_code == 409
        data = response.json()
        assert data["detail"]["success"] is False
        assert data["detail"]["error"] == "Folder Already Exists"

    def test_add_folder_invalid_path(self, client):
        """Test adding folder with invalid path."""
        request_data = {
            "folder_path": "/this/path/does/not/exist",
            "parent_folder_id": None,
            "taggingCompleted": False,
        }

        response = client.post("/folders/add-folder", json=request_data)

        assert response.status_code == 400
        data = response.json()
        assert data["detail"]["success"] is False
        assert data["detail"]["error"] == "Validation Error"

    @patch("app.routes.folders.os.access")
    def test_add_folder_permission_denied(
        self, mock_access, client, temp_folder_structure
    ):
        """A folder the process cannot read and traverse is rejected with 401."""
        mock_access.return_value = False

        folder_path = temp_folder_structure["photos"]
        request_data = {
            "folder_path": folder_path,
            "parent_folder_id": None,
            "taggingCompleted": False,
        }

        response = client.post("/folders/add-folder", json=request_data)

        assert response.status_code == 401
        data = response.json()
        assert data["detail"]["success"] is False
        assert data["detail"]["error"] == "Permission denied"

        # The mask matters: os.walk needs X_OK, so R_OK alone would admit a
        # readable-but-unsearchable folder and index nothing under it.
        mock_access.assert_called_once_with(folder_path, os.R_OK | os.X_OK)

    @patch("app.routes.folders.folder_util_add_folder_tree")
    @patch("app.routes.folders.db_update_parent_ids_for_subtree")
    @patch("app.routes.folders.db_find_parent_folder_id")
    @patch("app.routes.folders.db_folder_exists")
    def test_add_folder_with_parent_id(
        self,
        mock_folder_exists,
        mock_find_parent,
        mock_update_parent_ids,
        mock_add_folder_tree,
        client,
        temp_folder_structure,
    ):
        """Test adding folder with specified parent_folder_id."""

        mock_folder_exists.return_value = False
        mock_find_parent.return_value = (
            None  # Should not be called when parent_id provided
        )
        mock_add_folder_tree.return_value = ("child-folder-id", {})
        mock_update_parent_ids.return_value = None

        folder_path = temp_folder_structure["photos_2023"]
        request_data = {
            "folder_path": folder_path,
            "parent_folder_id": "parent-folder-id-123",
            "taggingCompleted": True,
        }

        response = client.post("/folders/add-folder", json=request_data)

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["data"]["folder_id"] == "child-folder-id"

        # parent_id was provided, so no lookup is needed.
        mock_find_parent.assert_not_called()

    @patch("app.routes.folders.folder_util_add_folder_tree")
    @patch("app.routes.folders.db_folder_exists")
    def test_add_folder_database_error(
        self, mock_folder_exists, mock_add_folder_tree, client, temp_folder_structure
    ):
        """Test handling database errors during folder addition."""
        mock_folder_exists.return_value = False
        mock_add_folder_tree.side_effect = Exception("Database connection failed")

        folder_path = temp_folder_structure["photos"]
        request_data = {
            "folder_path": folder_path,
            "parent_folder_id": None,
            "taggingCompleted": False,
        }

        response = client.post("/folders/add-folder", json=request_data)

        assert response.status_code == 500
        data = response.json()
        assert data["detail"]["success"] is False
        assert data["detail"]["error"] == "Internal server error"

    def test_add_folder_missing_required_field(self, client):
        """Test adding folder without required folder_path field."""
        request_data = {"parent_folder_id": None, "taggingCompleted": False}

        response = client.post("/folders/add-folder", json=request_data)

        assert response.status_code == 422  # Validation error

    @patch("app.routes.folders.folder_util_add_folder_tree")
    @patch("app.routes.folders.db_update_parent_ids_for_subtree")
    @patch("app.routes.folders.db_find_parent_folder_id")
    @patch("app.routes.folders.db_folder_exists")
    def test_add_folder_background_processing_called(
        self,
        mock_folder_exists,
        mock_find_parent,
        mock_update_parent_ids,
        mock_add_folder_tree,
        client,
        temp_folder_structure,
    ):
        """Test that background processing is triggered after successful folder addition."""

        mock_folder_exists.return_value = False
        mock_find_parent.return_value = None
        mock_add_folder_tree.return_value = ("test-folder-id", {})
        mock_update_parent_ids.return_value = None

        folder_path = temp_folder_structure["photos"]
        request_data = {
            "folder_path": folder_path,
            "parent_folder_id": None,
            "taggingCompleted": False,
        }

        response = client.post("/folders/add-folder", json=request_data)

        assert response.status_code == 200

        # Indexing pool used, AI/misc pool untouched
        # Access the app state through the client
        app_state = client.app.state
        app_state.indexing_executor.submit.assert_called_once()
        app_state.executor.submit.assert_not_called()

    @patch("app.routes.folders.folder_util_add_folder_tree")
    @patch("app.routes.folders.db_update_parent_ids_for_subtree")
    @patch("app.routes.folders.db_find_parent_folder_id")
    @patch("app.routes.folders.db_folder_exists")
    def test_add_folder_queues_tagging_sweep_once_indexing_completes(
        self,
        mock_folder_exists,
        mock_find_parent,
        mock_update_parent_ids,
        mock_add_folder_tree,
        client,
        temp_folder_structure,
    ):
        """A tagging sweep can start and finish before this folder's images
        are indexed (see _queue_post_index_tagging_sweep). Once indexing's
        future resolves, a catch-up sweep must be queued on the AI pool so
        those images don't sit untagged forever."""
        mock_folder_exists.return_value = False
        mock_find_parent.return_value = None
        mock_add_folder_tree.return_value = ("test-folder-id", {})
        mock_update_parent_ids.return_value = None

        app_state = client.app.state
        index_future: Future = Future()
        app_state.indexing_executor.submit.return_value = index_future

        request_data = {
            "folder_path": temp_folder_structure["photos"],
            "parent_folder_id": None,
            "taggingCompleted": False,
        }
        response = client.post("/folders/add-folder", json=request_data)
        assert response.status_code == 200

        # Indexing hasn't finished yet - no sweep queued yet
        app_state.executor.submit.assert_not_called()

        # Indexing finishes -> catch-up sweep must be queued now
        index_future.set_result(True)
        app_state.executor.submit.assert_called_once()

    # ============================================================================
    # POST /folders/enable-ai-tagging - Enable AI Tagging Tests
    # ============================================================================

    @patch("app.routes.folders.db_enable_ai_tagging_batch")
    def test_enable_ai_tagging_success(self, mock_enable_batch, client):
        """Test successfully enabling AI tagging for folders."""
        mock_enable_batch.return_value = 3  # 3 folders updated

        request_data = {"folder_ids": ["folder-1", "folder-2", "folder-3"]}

        response = client.post("/folders/enable-ai-tagging", json=request_data)

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "Successfully enabled AI tagging for 3 folder(s)" in data["message"]
        assert data["data"]["updated_count"] == 3
        assert data["data"]["folder_ids"] == ["folder-1", "folder-2", "folder-3"]

        mock_enable_batch.assert_called_once_with(["folder-1", "folder-2", "folder-3"])

    @patch("app.routes.folders.db_enable_ai_tagging_batch")
    def test_enable_ai_tagging_single_folder(self, mock_enable_batch, client):
        """Test enabling AI tagging for single folder."""
        mock_enable_batch.return_value = 1

        request_data = {"folder_ids": ["single-folder-id"]}

        response = client.post("/folders/enable-ai-tagging", json=request_data)

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["data"]["updated_count"] == 1

    def test_enable_ai_tagging_empty_list(self, client):
        """Test enabling AI tagging with empty folder_ids list."""
        request_data: dict[str, list[str]] = {"folder_ids": []}

        response = client.post("/folders/enable-ai-tagging", json=request_data)

        assert response.status_code == 400
        data = response.json()
        assert data["detail"]["success"] is False
        assert data["detail"]["error"] == "Validation Error"
        assert "No folder IDs provided" in data["detail"]["message"]

    def test_enable_ai_tagging_missing_field(self, client):
        """Test enabling AI tagging without folder_ids field."""
        request_data: dict[str, list[str]] = {}

        response = client.post("/folders/enable-ai-tagging", json=request_data)

        assert response.status_code == 422  # Validation error

    @patch("app.routes.folders.db_enable_ai_tagging_batch")
    def test_enable_ai_tagging_database_error(self, mock_enable_batch, client):
        """Test handling database errors during AI tagging enable."""
        mock_enable_batch.side_effect = Exception("Database error")

        request_data = {"folder_ids": ["folder-1", "folder-2"]}

        response = client.post("/folders/enable-ai-tagging", json=request_data)

        assert response.status_code == 500
        data = response.json()
        assert data["detail"]["success"] is False
        assert data["detail"]["error"] == "Internal server error"

    @patch("app.routes.folders.db_enable_ai_tagging_batch")
    def test_enable_ai_tagging_background_processing_called(
        self, mock_enable_batch, client
    ):
        """Test that background processing is triggered after enabling AI tagging."""
        mock_enable_batch.return_value = 2

        request_data = {"folder_ids": ["folder-1", "folder-2"]}

        response = client.post("/folders/enable-ai-tagging", json=request_data)

        assert response.status_code == 200

        # Verify background processing was triggered
        app_state = client.app.state
        app_state.executor.submit.assert_called_once()

    # ============================================================================
    # POST /folders/disable-ai-tagging - Disable AI Tagging Tests
    # ============================================================================

    @patch("app.routes.folders.db_disable_ai_tagging_batch")
    def test_disable_ai_tagging_success(self, mock_disable_batch, client):
        """Test successfully disabling AI tagging for folders."""
        mock_disable_batch.return_value = 5  # 5 folders updated

        request_data = {
            "folder_ids": ["folder-1", "folder-2", "folder-3", "folder-4", "folder-5"]
        }

        response = client.post("/folders/disable-ai-tagging", json=request_data)

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "Successfully disabled AI tagging for 5 folder(s)" in data["message"]
        assert data["data"]["updated_count"] == 5
        assert data["data"]["folder_ids"] == [
            "folder-1",
            "folder-2",
            "folder-3",
            "folder-4",
            "folder-5",
        ]

        mock_disable_batch.assert_called_once_with(
            ["folder-1", "folder-2", "folder-3", "folder-4", "folder-5"]
        )

    @patch("app.routes.folders.db_disable_ai_tagging_batch")
    def test_disable_ai_tagging_single_folder(self, mock_disable_batch, client):
        """Test disabling AI tagging for single folder."""
        mock_disable_batch.return_value = 1

        request_data = {"folder_ids": ["single-folder-id"]}

        response = client.post("/folders/disable-ai-tagging", json=request_data)

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["data"]["updated_count"] == 1

    def test_disable_ai_tagging_empty_list(self, client):
        """Test disabling AI tagging with empty folder_ids list."""
        request_data: dict[str, list[str]] = {"folder_ids": []}

        response = client.post("/folders/disable-ai-tagging", json=request_data)

        assert response.status_code == 400
        data = response.json()
        assert data["detail"]["success"] is False
        assert data["detail"]["error"] == "Validation Error"
        assert "No folder IDs provided" in data["detail"]["message"]

    def test_disable_ai_tagging_missing_field(self, client):
        """Test disabling AI tagging without folder_ids field."""
        request_data: dict[str, list[str]] = {}

        response = client.post("/folders/disable-ai-tagging", json=request_data)

        assert response.status_code == 422  # Validation error

    @patch("app.routes.folders.db_disable_ai_tagging_batch")
    def test_disable_ai_tagging_database_error(self, mock_disable_batch, client):
        """Test handling database errors during AI tagging disable."""
        mock_disable_batch.side_effect = Exception("Database connection failed")

        request_data = {"folder_ids": ["folder-1", "folder-2"]}

        response = client.post("/folders/disable-ai-tagging", json=request_data)

        assert response.status_code == 500
        data = response.json()
        assert data["detail"]["success"] is False
        assert data["detail"]["error"] == "Internal server error"

    @patch("app.routes.folders.db_disable_ai_tagging_batch")
    def test_disable_ai_tagging_no_background_processing(
        self, mock_disable_batch, client
    ):
        """Test that no background processing is triggered when disabling AI tagging."""
        mock_disable_batch.return_value = 2

        request_data = {"folder_ids": ["folder-1", "folder-2"]}

        response = client.post("/folders/disable-ai-tagging", json=request_data)

        assert response.status_code == 200

        # Unlike enable, disabling queues no background work.
        app_state = client.app.state
        app_state.executor.submit.assert_not_called()

    # ============================================================================
    # DELETE /folders/delete-folders - Delete Folders Tests
    # ============================================================================

    @patch("app.routes.folders.db_delete_folders_batch")
    def test_delete_folders_success(self, mock_delete_batch, client):
        """Test successfully deleting multiple folders."""
        mock_delete_batch.return_value = 3

        response = client.request(
            "DELETE",
            "/folders/delete-folders",
            content='{"folder_ids": ["folder-1", "folder-2", "folder-3"]}',
            headers={"Content-Type": "application/json"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "Successfully deleted 3 folder(s)" in data["message"]
        assert data["data"]["deleted_count"] == 3
        assert data["data"]["folder_ids"] == ["folder-1", "folder-2", "folder-3"]

        mock_delete_batch.assert_called_once_with(
            ["folder-1", "folder-2", "folder-3"], keep_subfolders=False
        )

    @patch("app.routes.folders.db_delete_folders_batch")
    def test_delete_folders_keep_subfolders_flag_forwarded(
        self, mock_delete_batch, client
    ):
        """keep_subfolders from the request body reaches the DB layer."""
        mock_delete_batch.return_value = 1

        response = client.request(
            "DELETE",
            "/folders/delete-folders",
            content='{"folder_ids": ["folder-1"], "keep_subfolders": true}',
            headers={"Content-Type": "application/json"},
        )

        assert response.status_code == 200
        mock_delete_batch.assert_called_once_with(["folder-1"], keep_subfolders=True)

    @patch("app.utils.memory_curator.memory_curator_prune_empty")
    @patch("app.routes.folders.db_delete_folders_batch")
    def test_delete_folders_background_processing_called(
        self, mock_delete_batch: MagicMock, mock_prune: MagicMock, client: TestClient
    ) -> None:
        """Pruning and re-curation are both triggered after deleting folders."""
        mock_delete_batch.return_value = 3

        response = client.request(
            "DELETE",
            "/folders/delete-folders",
            content='{"folder_ids": ["folder-1", "folder-2", "folder-3"]}',
            headers={"Content-Type": "application/json"},
        )

        assert response.status_code == 200

        # Empty memories are pruned synchronously, before the response returns.
        mock_prune.assert_called_once_with()

        # The heavier curation pass still runs in the background.
        app_state = client.app.state
        app_state.executor.submit.assert_called_once_with(
            _curate_memories, "folder_delete"
        )

    @patch("app.utils.memory_curator.memory_curator_prune_empty")
    @patch("app.routes.folders.db_delete_folders_batch")
    def test_delete_folders_survives_curation_submission_failure(
        self, mock_delete_batch: MagicMock, mock_prune: MagicMock, client: TestClient
    ) -> None:
        """
        A broken/shutdown executor must not turn an already-successful
        delete into a failure response -- the background curation pass is
        best-effort on top of a delete that already happened.
        """
        mock_delete_batch.return_value = 3
        client.app.state.executor.submit.side_effect = RuntimeError(
            "cannot schedule new futures after shutdown"
        )

        response = client.request(
            "DELETE",
            "/folders/delete-folders",
            content='{"folder_ids": ["folder-1", "folder-2", "folder-3"]}',
            headers={"Content-Type": "application/json"},
        )

        assert response.status_code == 200
        assert response.json()["data"]["deleted_count"] == 3

        # The synchronous prune is unaffected by the background submit
        # failing -- the two are independent try/excepts.
        mock_prune.assert_called_once_with()
        client.app.state.executor.submit.assert_called_once()

    @patch("app.utils.memory_curator.memory_curator_prune_empty")
    @patch("app.routes.folders.db_delete_folders_batch")
    def test_delete_folders_survives_pruning_failure(
        self, mock_delete_batch: MagicMock, mock_prune: MagicMock, client: TestClient
    ) -> None:
        """Mirror of the submit-failure test -- prune failing doesn't block it either."""
        mock_delete_batch.return_value = 3
        mock_prune.side_effect = RuntimeError("prune failed")

        response = client.request(
            "DELETE",
            "/folders/delete-folders",
            content='{"folder_ids": ["folder-1"]}',
            headers={"Content-Type": "application/json"},
        )

        assert response.status_code == 200
        client.app.state.executor.submit.assert_called_once_with(
            _curate_memories, "folder_delete"
        )

    @patch("app.routes.folders.db_delete_folders_batch")
    def test_delete_folders_single_folder(self, mock_delete_batch, client):
        """Test deleting a single folder."""
        mock_delete_batch.return_value = 1

        response = client.request(
            "DELETE",
            "/folders/delete-folders",
            content='{"folder_ids": ["single-folder-id"]}',
            headers={"Content-Type": "application/json"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["data"]["deleted_count"] == 1

    def test_delete_folders_empty_list(self, client):
        """Test deleting folders with empty folder_ids list."""
        response = client.request(
            "DELETE",
            "/folders/delete-folders",
            content='{"folder_ids": []}',
            headers={"Content-Type": "application/json"},
        )

        assert response.status_code == 400
        data = response.json()
        assert data["detail"]["success"] is False
        assert data["detail"]["error"] == "Validation Error"
        assert "No folder IDs provided" in data["detail"]["message"]

    @patch("app.routes.folders.db_delete_folders_batch")
    def test_delete_folders_database_error(self, mock_delete_batch, client):
        """Test handling database errors during folder deletion."""
        mock_delete_batch.side_effect = Exception("Database connection failed")

        response = client.request(
            "DELETE",
            "/folders/delete-folders",
            content='{"folder_ids": ["folder-1", "folder-2"]}',
            headers={"Content-Type": "application/json"},
        )

        assert response.status_code == 500
        data = response.json()
        assert data["detail"]["success"] is False
        assert data["detail"]["error"] == "Internal server error"

    # ============================================================================
    # GET /folders/all-folders - Get All Folders Tests
    # ============================================================================

    @patch("app.routes.folders.db_get_all_folder_details")
    def test_get_all_folders_success(
        self, mock_get_all_folders, client, sample_folder_details
    ):
        """Test successfully retrieving all folders."""
        mock_get_all_folders.return_value = sample_folder_details

        response = client.get("/folders/all-folders")

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "Successfully retrieved 2 folder(s)" in data["message"]
        assert data["data"]["total_count"] == 2
        assert len(data["data"]["folders"]) == 2

        # Check first folder details
        first_folder = data["data"]["folders"][0]
        assert first_folder["folder_id"] == "folder-id-1"
        assert first_folder["folder_path"] == "/home/user/photos"
        assert first_folder["parent_folder_id"] is None
        assert first_folder["AI_Tagging"] is True
        assert first_folder["taggingCompleted"] is False
        # The video-only fixture folder must surface its media counts.
        assert first_folder["image_count"] == 0
        assert first_folder["video_count"] == 7

        mock_get_all_folders.assert_called_once()

    @patch("app.routes.folders.db_get_all_folder_details")
    def test_get_all_folders_empty(self, mock_get_all_folders, client):
        """Test retrieving all folders when none exist."""
        mock_get_all_folders.return_value = []

        response = client.get("/folders/all-folders")

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "Successfully retrieved 0 folder(s)" in data["message"]
        assert data["data"]["total_count"] == 0
        assert data["data"]["folders"] == []

    @patch("app.routes.folders.db_get_all_folder_details")
    def test_get_all_folders_database_error(self, mock_get_all_folders, client):
        """Test handling database errors during folder retrieval."""
        mock_get_all_folders.side_effect = Exception("Database connection failed")

        response = client.get("/folders/all-folders")

        assert response.status_code == 500
        data = response.json()
        assert data["detail"]["success"] is False
        assert data["detail"]["error"] == "Internal server error"

    # ============================================================================
    # Edge Cases and Error Handling Tests
    # ============================================================================

    def test_add_folder_malformed_json(self, client):
        """Test adding folder with malformed JSON."""
        response = client.post(
            "/folders/add-folder",
            content='{"malformed_json": true}',
            headers={"Content-Type": "application/json"},
        )

        assert response.status_code == 422

    @patch("app.routes.folders.db_enable_ai_tagging_batch")
    def test_enable_ai_tagging_partial_update(self, mock_enable_batch, client):
        """Test enabling AI tagging when only some folders are updated."""
        mock_enable_batch.return_value = 2

        request_data = {
            "folder_ids": [
                "existing-folder-1",
                "existing-folder-2",
                "non-existent-folder",
            ]
        }

        response = client.post("/folders/enable-ai-tagging", json=request_data)

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["data"]["updated_count"] == 2

    @patch("app.routes.folders.db_disable_ai_tagging_batch")
    def test_disable_ai_tagging_no_folders_updated(self, mock_disable_batch, client):
        """Test disabling AI tagging when no folders are actually updated."""
        mock_disable_batch.return_value = 0

        request_data = {
            "folder_ids": ["non-existent-folder-1", "non-existent-folder-2"]
        }

        response = client.post("/folders/disable-ai-tagging", json=request_data)

        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["data"]["updated_count"] == 0

    # ============================================================================
    # Unit Tests
    # ============================================================================


class TestFoldersUnit:

    def test_db_insert_folders_batch(self, test_db):

        db_insert_folders_batch(
            [
                ("folder-id-1", "/tmp/photos", None, 1693526400, True, False),
                ("folder-id-2", "/tmp/docs", None, 1693526500, False, True),
            ]
        )

        conn = sqlite3.connect(test_db)
        rows = conn.execute(
            "SELECT folder_id FROM folders ORDER BY folder_id"
        ).fetchall()
        conn.close()

        assert rows == [("folder-id-1",), ("folder-id-2",)]

    @patch("app.database.folders.sqlite3.connect")
    def test_db_insert_folders_batch_error(self, mock_connect, test_db):
        mock_conn = MagicMock()
        mock_cursor = MagicMock()

        mock_connect.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor

        mock_cursor.executemany.side_effect = sqlite3.Error(
            "Database connection failed"
        )

        with pytest.raises(sqlite3.Error):
            db_insert_folders_batch(
                [("folder-id-1", "/tmp/photos", None, 1693526400, True, False)]
            )

        mock_conn.rollback.assert_called_once()
        mock_conn.close.assert_called_once()

    def test_db_insert_folder_generates_uuid_when_folder_id_none(
        self, test_db, tmp_path
    ):
        folder = tmp_path / "photos"
        folder.mkdir()
        fake_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
        # test_db already patches DATABASE_PATH, so only uuid4 needs stubbing
        with patch("app.database.folders.uuid.uuid4", return_value=fake_uuid):
            result = db_insert_folder(str(folder), folder_id=None)
        assert result == str(fake_uuid)

    def test_db_insert_folder_success(self, test_db, tmp_path):

        folder = tmp_path / "photos"
        folder.mkdir()

        result = db_insert_folder(str(folder), folder_id="folder-id-1")

        assert result == "folder-id-1"
        assert db_folder_exists(str(folder)) is True

    def test_db_insert_folder_existing_returns_existing_id(self, test_db, tmp_path):

        folder = tmp_path / "photos"
        folder.mkdir()

        first_id = db_insert_folder(str(folder), folder_id="folder-id-1")
        second_id = db_insert_folder(str(folder), folder_id="folder-id-2")

        assert first_id == "folder-id-1"
        assert second_id == "folder-id-1"

    def test_db_insert_folder_invalid_directory(self, test_db):

        with pytest.raises(ValueError):
            db_insert_folder("/path/does/not/exist")

    def test_db_get_folder_id_from_path(self, test_db, tmp_path):

        folder = tmp_path / "docs"
        folder.mkdir()

        db_insert_folder(str(folder), folder_id="folder-id-1")

        result = db_get_folder_id_from_path(str(folder))

        assert result == "folder-id-1"

    def test_db_get_folder_path_from_id(self, test_db, tmp_path):

        folder = tmp_path / "docs"
        folder.mkdir()

        db_insert_folder(str(folder), folder_id="folder-id-1")

        result = db_get_folder_path_from_id("folder-id-1")

        assert result == os.path.abspath(str(folder))

    def test_db_get_all_folders(self, test_db):

        db_insert_folders_batch(
            [
                ("folder-id-1", "/tmp/photos", None, 1693526400, True, False),
                ("folder-id-2", "/tmp/docs", None, 1693526500, False, True),
            ]
        )

        result = db_get_all_folders()

        assert set(result) == {"/tmp/photos", "/tmp/docs"}

    def test_db_get_all_folder_ids(self, test_db):

        db_insert_folders_batch(
            [
                ("folder-id-1", "/tmp/photos", None, 1693526400, True, False),
                ("folder-id-2", "/tmp/docs", None, 1693526500, False, True),
            ]
        )

        result = db_get_all_folder_ids()

        assert set(result) == {"folder-id-1", "folder-id-2"}

    @patch("app.database.folders.sqlite3.connect")
    def test_db_delete_folders_batch_error(self, mock_connect, test_db):
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_connect.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.execute.side_effect = sqlite3.Error("Database connection failed")
        with pytest.raises(sqlite3.Error):
            db_delete_folders_batch(["folder-id-1"])
        mock_conn.rollback.assert_called_once()
        mock_conn.close.assert_called_once()

    def test_db_delete_folders_batch_empty_list(self, test_db):
        result = db_delete_folders_batch([])
        assert result == 0

    def test_db_delete_folders_batch_success(self, test_db):

        db_insert_folders_batch(
            [
                ("folder-id-1", "/tmp/photos", None, 1693526400, True, False),
                ("folder-id-2", "/tmp/docs", None, 1693526500, False, True),
            ]
        )

        result = db_delete_folders_batch(["folder-id-1"])

        assert result == 1
        assert db_get_folder_path_from_id("folder-id-1") is None
        assert db_get_folder_path_from_id("folder-id-2") == "/tmp/docs"

    @staticmethod
    def _parent_of(db_path, folder_id):
        conn = sqlite3.connect(db_path)
        try:
            row = conn.execute(
                "SELECT parent_folder_id FROM folders WHERE folder_id = ?",
                (folder_id,),
            ).fetchone()
            return row[0] if row else "MISSING"
        finally:
            conn.close()

    def _insert_tree(self, test_db):
        # root -> mid -> leaf, plus a sibling under root
        db_insert_folders_batch(
            [
                ("root", "/tmp/root", None, 1, False, False),
                ("mid", "/tmp/root/mid", None, 1, False, False),
                ("leaf", "/tmp/root/mid/leaf", None, 1, False, False),
                ("side", "/tmp/root/side", None, 1, False, False),
            ]
        )
        conn = sqlite3.connect(test_db)
        conn.executemany(
            "UPDATE folders SET parent_folder_id = ? WHERE folder_id = ?",
            [("root", "mid"), ("mid", "leaf"), ("root", "side")],
        )
        conn.commit()
        conn.close()

    def test_db_delete_folders_batch_cascades_by_default(self, test_db):
        self._insert_tree(test_db)

        # rowcount only counts the directly deleted row, cascaded rows are not included
        assert db_delete_folders_batch(["root"]) == 1
        assert self._parent_of(test_db, "mid") == "MISSING"
        assert self._parent_of(test_db, "leaf") == "MISSING"

    def test_db_delete_folders_batch_keep_subfolders_top_level(self, test_db):
        self._insert_tree(test_db)

        assert db_delete_folders_batch(["root"], keep_subfolders=True) == 1
        assert self._parent_of(test_db, "root") == "MISSING"
        # direct children become top-level, deeper folders stay under them
        assert self._parent_of(test_db, "mid") is None
        assert self._parent_of(test_db, "side") is None
        assert self._parent_of(test_db, "leaf") == "mid"

    def test_db_delete_folders_batch_keep_subfolders_reparents_to_grandparent(
        self, test_db
    ):
        self._insert_tree(test_db)

        assert db_delete_folders_batch(["mid"], keep_subfolders=True) == 1
        assert self._parent_of(test_db, "leaf") == "root"
        assert self._parent_of(test_db, "side") == "root"

    def test_db_delete_folders_batch_keep_subfolders_skips_deleted_chain(self, test_db):
        self._insert_tree(test_db)

        # deleting root and mid together must not take leaf down with them
        db_delete_folders_batch(["root", "mid"], keep_subfolders=True)
        assert self._parent_of(test_db, "root") == "MISSING"
        assert self._parent_of(test_db, "mid") == "MISSING"
        assert self._parent_of(test_db, "leaf") is None
        assert self._parent_of(test_db, "side") is None

    def test_db_delete_folders_batch_keep_subfolders_keeps_subfolder_images(
        self, test_db
    ):
        self._insert_tree(test_db)
        conn = sqlite3.connect(test_db)
        conn.executemany(
            "INSERT INTO images (id, path, folder_id, thumbnailPath, metadata, isTagged)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("img-root", "/tmp/root/a.jpg", "root", "/t/a.jpg", "{}", 0),
                ("img-mid", "/tmp/root/mid/b.jpg", "mid", "/t/b.jpg", "{}", 0),
            ],
        )
        conn.commit()
        conn.close()

        db_delete_folders_batch(["root"], keep_subfolders=True)

        conn = sqlite3.connect(test_db)
        remaining = {r[0] for r in conn.execute("SELECT id FROM images")}
        conn.close()
        # the deleted folder's own image goes, the kept subfolder's image stays
        assert remaining == {"img-mid"}

    def test_db_delete_folders_batch_keep_subfolders_rolls_back_on_delete_failure(
        self, test_db
    ):
        """If the DELETE fails after children were re-parented, nothing sticks."""
        self._insert_tree(test_db)
        conn = sqlite3.connect(test_db)
        conn.executemany(
            "INSERT INTO images (id, path, folder_id, thumbnailPath, metadata, isTagged)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("img-root", "/tmp/root/a.jpg", "root", "/t/a.jpg", "{}", 0),
                ("img-mid", "/tmp/root/mid/b.jpg", "mid", "/t/b.jpg", "{}", 0),
            ],
        )
        # A real failure, raised by SQLite itself on the DELETE only, so the
        # re-parenting UPDATE before it succeeds first.
        conn.execute(
            "CREATE TRIGGER block_folder_delete BEFORE DELETE ON folders "
            "BEGIN SELECT RAISE(ABORT, 'delete blocked'); END;"
        )
        conn.commit()
        conn.close()

        statements: list[str] = []
        real_connect = sqlite3.connect

        def tracing_connect(*args, **kwargs):
            traced = real_connect(*args, **kwargs)
            traced.set_trace_callback(statements.append)
            return traced

        with patch("app.database.folders.sqlite3.connect", side_effect=tracing_connect):
            with pytest.raises(sqlite3.Error, match="delete blocked"):
                db_delete_folders_batch(["root"], keep_subfolders=True)

        # the test only means something if the move really ran before the failure
        assert any(
            st.lstrip().startswith("UPDATE folders") for st in statements
        ), "re-parenting never ran"
        assert any(st.startswith("DELETE FROM folders") for st in statements)

        # ...and it was undone: same folders, same parent links, same images
        check = sqlite3.connect(test_db)
        try:
            folders = dict(
                check.execute("SELECT folder_id, parent_folder_id FROM folders")
            )
            images = {r[0] for r in check.execute("SELECT id FROM images")}
        finally:
            check.close()
        assert folders == {
            "root": None,
            "mid": "root",
            "leaf": "mid",
            "side": "root",
        }
        assert images == {"img-root", "img-mid"}

    def test_db_delete_folder_success(self, test_db, tmp_path):

        folder = tmp_path / "photos"
        folder.mkdir()

        db_insert_folder(str(folder), folder_id="folder-id-1")
        db_delete_folder(str(folder))

        assert db_folder_exists(str(folder)) is False

    def test_db_delete_folder_not_exists(self, test_db, tmp_path):

        folder = tmp_path / "missing"
        folder.mkdir()

        with pytest.raises(ValueError):
            db_delete_folder(str(folder))

    def test_db_update_parent_ids_for_subtree(self, test_db):

        db_insert_folders_batch(
            [
                ("root-id", "/tmp/root", None, 1693526400, True, False),
                ("child-id", "/tmp/root/child", None, 1693526500, True, False),
            ]
        )

        db_update_parent_ids_for_subtree(
            "/tmp/root",
            {
                "/tmp/root": ("root-id", None),
                "/tmp/root/child": ("child-id", "root-id"),
            },
        )

        conn = sqlite3.connect(test_db)
        parent_id = conn.execute(
            "SELECT parent_folder_id FROM folders WHERE folder_id = ?",
            ("child-id",),
        ).fetchone()[0]
        conn.close()

        assert parent_id == "root-id"

    def test_db_update_parent_ids_for_subtree_preserves_existing_parent(self, test_db):
        # The update only rewrites rows whose parent_folder_id is still NULL
        db_insert_folders_batch(
            [
                ("root-id", "/tmp/root", None, 1693526400, True, False),
                ("child-id", "/tmp/root/child", "old-parent", 1693526500, True, False),
            ]
        )

        db_update_parent_ids_for_subtree(
            "/tmp/root",
            {"/tmp/root/child": ("child-id", "root-id")},
        )

        conn = sqlite3.connect(test_db)
        try:
            parent_id = conn.execute(
                "SELECT parent_folder_id FROM folders WHERE folder_id = ?",
                ("child-id",),
            ).fetchone()[0]
        finally:
            conn.close()

        assert parent_id == "old-parent"

    def test_db_folder_exists_true_false(self, test_db, tmp_path):

        folder = tmp_path / "photos"
        folder.mkdir()

        db_insert_folder(str(folder), folder_id="folder-id-1")

        assert db_folder_exists(str(folder)) is True
        assert db_folder_exists(str(tmp_path / "missing")) is False

    def test_db_find_parent_folder_id_root_returns_none(self, test_db):
        # Takes test_db even though the root check short-circuits, so a future
        # change can't silently point this at the real user database.
        result = db_find_parent_folder_id("/")
        assert result is None

    def test_db_find_parent_folder_id_found(self, test_db):
        conn = sqlite3.connect(test_db)
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO folders (folder_id, folder_path) VALUES (?, ?)",
            ("parent-id", "/tmp/photos"),
        )
        conn.commit()
        conn.close()
        result = db_find_parent_folder_id("/tmp/photos/2024")
        assert result == "parent-id"

    def test_db_find_parent_folder_id_not_found(self, test_db):
        # The fixture already yields an empty schema; nothing to seed here
        result = db_find_parent_folder_id("/tmp/photos/2024")
        assert result is None

    def test_db_update_ai_tagging_batch(self, test_db):
        conn = sqlite3.connect(test_db)
        conn.execute(
            "INSERT INTO folders (folder_id, folder_path, AI_Tagging) VALUES (?, ?, ?)",
            ("tmp", "/tmp", False),
        )
        conn.commit()
        conn.close()

        assert db_update_ai_tagging_batch(["tmp"], True) == 1

        # rowcount alone can't tell right column/value from wrong: read it back
        conn = sqlite3.connect(test_db)
        try:
            ai_tagging = conn.execute(
                "SELECT AI_Tagging FROM folders WHERE folder_id = ?", ("tmp",)
            ).fetchone()[0]
        finally:
            conn.close()
        assert ai_tagging == 1

    def test_db_update_ai_tagging_batch_empty_list(self, test_db):
        assert db_update_ai_tagging_batch([], True) == 0

    @patch("app.database.folders.sqlite3.connect")
    def test_db_update_ai_tagging_batch_sqlite_error(self, mock_connect, test_db):
        mock_conn = MagicMock()
        mock_cursor = MagicMock()

        mock_connect.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor

        mock_cursor.execute.side_effect = sqlite3.Error("fake db error")

        with pytest.raises(sqlite3.Error):
            db_update_ai_tagging_batch(["folder-id-1"], False)

        mock_conn.rollback.assert_called_once()
        mock_conn.close.assert_called_once()

    @patch("app.database.folders.db_update_ai_tagging_batch")
    def test_db_enable_ai_tagging_batch(self, mock_update_batch, test_db):
        mock_update_batch.return_value = 1
        result = db_enable_ai_tagging_batch(["tmp"])
        assert result == 1
        mock_update_batch.assert_called_once_with(["tmp"], True)

    @patch("app.database.folders.db_update_ai_tagging_batch")
    def test_db_disable_ai_tagging_batch(self, mock_update_batch, test_db):
        mock_update_batch.return_value = 1
        result = db_disable_ai_tagging_batch(["tmp"])
        assert result == 1
        mock_update_batch.assert_called_once_with(["tmp"], False)

    def test_db_get_folder_ids_by_path_prefix(self, test_db):
        conn = sqlite3.connect(test_db)
        cursor = conn.cursor()
        cursor.executemany(
            "INSERT INTO folders (folder_id, folder_path) VALUES (?, ?)",
            [
                ("folder-id-1", "/tmp/photos"),
                ("folder-id-2", "/tmp/photos/2024"),
                ("folder-id-3", "/other/documents"),
            ],
        )
        conn.commit()
        conn.close()
        result = db_get_folder_ids_by_path_prefix("/tmp")
        # The query has no ORDER BY, so row order isn't part of the contract
        assert set(result) == {
            ("folder-id-1", "/tmp/photos"),
            ("folder-id-2", "/tmp/photos/2024"),
        }

    def test_db_get_folder_ids_by_paths(self, test_db):
        conn = sqlite3.connect(test_db)
        folder1 = os.path.abspath("test_folder_1")
        folder2 = os.path.abspath("test_folder_2")
        conn.execute(
            "INSERT INTO folders (folder_id, folder_path) VALUES (?, ?)",
            ("id_1", folder1),
        )
        conn.execute(
            "INSERT INTO folders (folder_id, folder_path) VALUES (?, ?)",
            ("id_2", folder2),
        )
        conn.commit()
        conn.close()
        result = db_get_folder_ids_by_paths(
            [
                "test_folder_1",
                "test_folder_2",
            ]
        )
        assert result == {
            folder1: "id_1",
            folder2: "id_2",
        }

    def test_db_get_folder_ids_by_paths_empty(self, test_db):
        result = db_get_folder_ids_by_paths([])
        assert result == {}

    def test_db_get_all_folder_details(self, test_db):
        conn = sqlite3.connect(test_db)
        # Name the columns: a positional INSERT binds to the wrong ones, since
        # parent_folder_id precedes folder_path in the real schema.
        conn.execute(
            """
            INSERT INTO folders (folder_id, folder_path, parent_folder_id,
                                 last_modified_time, AI_Tagging, taggingCompleted)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("folder-id-1", "/home/user/photos", None, 1693526400, True, False),
        )
        conn.executemany(
            "INSERT INTO images (id, path, folder_id) VALUES (?, ?, ?)",
            [
                ("img-1", "/home/user/photos/a.jpg", "folder-id-1"),
                ("img-2", "/home/user/photos/b.jpg", "folder-id-1"),
            ],
        )
        conn.commit()
        conn.close()
        result = db_get_all_folder_details()
        assert result == [
            (
                "folder-id-1",
                "/home/user/photos",
                None,
                1693526400,
                1,  # AI_Tagging
                0,  # taggingCompleted
                "not_started",  # indexing_status (schema default)
                2,  # image_count
                0,  # video_count
            )
        ]

    def test_db_get_all_folder_details_counts_videos(self, test_db):
        """Distinct image/video counts on both sides of the media join.

        The mixed folder deliberately has >1 of each: the images x videos
        join fans out to 2*2=4 rows, so counting anything but DISTINCT ids
        would over-report. A separate video-only folder pins image_count=0.
        """
        conn = sqlite3.connect(test_db)
        conn.executemany(
            """
            INSERT INTO folders (folder_id, folder_path, parent_folder_id,
                                 last_modified_time, AI_Tagging, taggingCompleted)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                ("mixed", "/home/user/media", None, 1693526400, True, False),
                ("videos-only", "/home/user/clips", None, 1693526400, True, False),
            ],
        )
        conn.executemany(
            "INSERT INTO images (id, path, folder_id) VALUES (?, ?, ?)",
            [
                ("img-1", "/home/user/media/a.jpg", "mixed"),
                ("img-2", "/home/user/media/b.jpg", "mixed"),
            ],
        )
        conn.executemany(
            "INSERT INTO videos (id, path, folder_id) VALUES (?, ?, ?)",
            [
                ("vid-1", "/home/user/media/a.mp4", "mixed"),
                ("vid-2", "/home/user/media/b.mp4", "mixed"),
                ("vid-3", "/home/user/clips/c.mp4", "videos-only"),
            ],
        )
        conn.commit()
        conn.close()

        # (image_count, video_count) keyed by folder_id, order-independent.
        counts = {row[0]: (row[7], row[8]) for row in db_get_all_folder_details()}
        assert counts["mixed"] == (2, 2)
        assert counts["videos-only"] == (0, 1)

    def test_db_get_direct_child_folders(self, test_db):
        conn = sqlite3.connect(test_db)
        conn.execute(
            "INSERT INTO folders (folder_id, folder_path, parent_folder_id) VALUES (?, ?, ?)",
            ("root", "/root", None),
        )
        conn.execute(
            "INSERT INTO folders (folder_id, folder_path, parent_folder_id) VALUES (?, ?, ?)",
            ("child_1", "/root/child1", "root"),
        )
        conn.execute(
            "INSERT INTO folders (folder_id, folder_path, parent_folder_id) VALUES (?, ?, ?)",
            ("child_2", "/root/child2", "root"),
        )
        conn.execute(
            "INSERT INTO folders (folder_id, folder_path, parent_folder_id) VALUES (?, ?, ?)",
            ("grandchild", "/root/child1/grandchild", "child_1"),
        )
        conn.commit()
        conn.close()
        result = db_get_direct_child_folders("root")
        assert set(result) == {
            ("child_1", "/root/child1"),
            ("child_2", "/root/child2"),
        }


# ============================================================================
# Integration & Workflow Tests
# ============================================================================
class TestFoldersIntegration:
    @patch("app.routes.folders.folder_util_add_folder_tree")
    @patch("app.routes.folders.db_update_parent_ids_for_subtree")
    @patch("app.routes.folders.db_find_parent_folder_id")
    @patch("app.routes.folders.db_folder_exists")
    @patch("app.routes.folders.db_enable_ai_tagging_batch")
    def test_complete_folder_workflow(
        self,
        mock_enable_batch,
        mock_folder_exists,
        mock_find_parent,
        mock_update_parent_ids,
        mock_add_folder_tree,
        client,
        temp_folder_structure,
    ):
        """Test complete folder workflow: add folder -> enable AI tagging."""
        mock_folder_exists.return_value = False
        mock_find_parent.return_value = None
        mock_add_folder_tree.return_value = ("new-folder-id", {})
        mock_update_parent_ids.return_value = None

        mock_enable_batch.return_value = 1

        folder_path = temp_folder_structure["photos"]

        add_request = {
            "folder_path": folder_path,
            "parent_folder_id": None,
            "taggingCompleted": False,
        }

        add_response = client.post("/folders/add-folder", json=add_request)
        assert add_response.status_code == 200
        folder_id = add_response.json()["data"]["folder_id"]

        enable_request = {"folder_ids": [folder_id]}

        enable_response = client.post("/folders/enable-ai-tagging", json=enable_request)
        assert enable_response.status_code == 200
        assert enable_response.json()["data"]["updated_count"] == 1

        mock_add_folder_tree.assert_called_once()
        mock_enable_batch.assert_called_once_with([folder_id])

    @patch("app.routes.folders.db_enable_ai_tagging_batch")
    @patch("app.routes.folders.db_disable_ai_tagging_batch")
    def test_ai_tagging_toggle_workflow(
        self, mock_disable_batch, mock_enable_batch, client
    ):
        """Test toggling AI tagging on and off for folders."""
        folder_ids = ["folder-1", "folder-2"]

        mock_enable_batch.return_value = 2
        mock_disable_batch.return_value = 2

        enable_request = {"folder_ids": folder_ids}
        enable_response = client.post("/folders/enable-ai-tagging", json=enable_request)
        assert enable_response.status_code == 200
        assert enable_response.json()["data"]["updated_count"] == 2

        disable_request = {"folder_ids": folder_ids}
        disable_response = client.post(
            "/folders/disable-ai-tagging", json=disable_request
        )
        assert disable_response.status_code == 200
        assert disable_response.json()["data"]["updated_count"] == 2

        mock_enable_batch.assert_called_once_with(folder_ids)
        mock_disable_batch.assert_called_once_with(folder_ids)

    @patch("app.routes.folders.folder_util_add_folder_tree")
    @patch("app.routes.folders.db_update_parent_ids_for_subtree")
    @patch("app.routes.folders.db_find_parent_folder_id")
    @patch("app.routes.folders.db_folder_exists")
    def test_nested_folder_addition_workflow(
        self,
        mock_folder_exists,
        mock_find_parent,
        mock_update_parent_ids,
        mock_add_folder_tree,
        client,
        temp_folder_structure,
    ):
        """Test adding nested folders with parent-child relationships."""
        mock_folder_exists.return_value = False
        mock_add_folder_tree.return_value = ("folder-id", {})
        mock_update_parent_ids.return_value = None

        def mock_find_parent_side_effect(folder_path):
            if "2023" in folder_path or "2024" in folder_path:
                return "photos-parent-id"
            return None

        mock_find_parent.side_effect = mock_find_parent_side_effect

        parent_request = {
            "folder_path": temp_folder_structure["photos"],
            "parent_folder_id": None,
            "taggingCompleted": False,
        }

        parent_response = client.post("/folders/add-folder", json=parent_request)
        assert parent_response.status_code == 200

        child_request = {
            "folder_path": temp_folder_structure["photos_2023"],
            "parent_folder_id": None,
            "taggingCompleted": False,
        }

        child_response = client.post("/folders/add-folder", json=child_request)
        assert child_response.status_code == 200

        assert mock_find_parent.call_count >= 1

    @patch("app.routes.folders.db_delete_folders_batch")
    @patch("app.routes.folders.db_enable_ai_tagging_batch")
    def test_complete_folder_lifecycle(
        self, mock_enable_batch, mock_delete_batch, client
    ):
        """Test complete folder lifecycle: enable AI -> delete."""
        folder_ids = ["folder-1", "folder-2"]

        # Enable AI tagging
        mock_enable_batch.return_value = 2
        enable_request = {"folder_ids": folder_ids}
        enable_response = client.post("/folders/enable-ai-tagging", json=enable_request)
        assert enable_response.status_code == 200

        # Delete folders
        mock_delete_batch.return_value = 2
        delete_response = client.request(
            "DELETE",
            "/folders/delete-folders",
            content='{"folder_ids": ["folder-1", "folder-2"]}',
            headers={"Content-Type": "application/json"},
        )
        assert delete_response.status_code == 200
        assert delete_response.json()["data"]["deleted_count"] == 2

        mock_enable_batch.assert_called_once_with(folder_ids)
        mock_delete_batch.assert_called_once_with(folder_ids, keep_subfolders=False)


# ##############################
# Renamed and moved folders
# ##############################


@pytest.fixture
def library_db(test_db, monkeypatch):
    """The folder test database plus the album tables a library's photos join."""
    monkeypatch.setattr("app.database.albums.DATABASE_PATH", test_db)
    # Adding to an album goes through the shared connection helper.
    monkeypatch.setattr("app.database.connection.DATABASE_PATH", test_db)
    db_create_albums_table()
    db_create_album_images_table()
    return test_db


def _index_photo(folder_id: str, path: str) -> str:
    """Write a photo and record it the way a folder scan does."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"photo")
    image_id = str(uuid.uuid4())
    db_bulk_insert_images(
        [
            {
                "id": image_id,
                "path": path,
                "folder_id": folder_id,
                "thumbnailPath": f"{path}.thumbnail.jpg",
                "metadata": json.dumps({"file_size": os.path.getsize(path)}),
                "isTagged": True,
                "isEmbedded": False,
                "latitude": None,
                "longitude": None,
                "captured_at": None,
            }
        ]
    )
    return image_id


def _folder_row(db_path: str, folder_id: str):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(
            "SELECT folder_path, parent_folder_id, AI_Tagging FROM folders "
            "WHERE folder_id = ?",
            (folder_id,),
        ).fetchone()
    finally:
        conn.close()


class TestSyncFolderRenames:
    def test_renamed_folder_keeps_its_photos_albums_and_settings(
        self, client, library_db, tmp_path
    ):
        photos = str(tmp_path / "Photos")
        trip = os.path.join(photos, "Trip")
        db_insert_folders_batch(
            [
                ("root-id", photos, None, 0, False, None),
                ("trip-id", trip, "root-id", 0, True, True),
            ]
        )
        image_id = _index_photo("trip-id", os.path.join(trip, "beach.jpg"))
        db_toggle_image_favourite_status(image_id)
        db_insert_album("album-id", "Trip album")
        db_add_images_to_album("album-id", [image_id])

        renamed = os.path.join(photos, "Goa Trip 2026")
        os.rename(trip, renamed)
        response = client.post(
            "/folders/sync-folder",
            json={"folder_path": photos, "folder_id": "root-id"},
        )

        assert response.status_code == 200
        image = db_get_image_by_id(image_id)
        assert image is not None, "the renamed folder's photo was deleted"
        assert image["path"] == os.path.join(renamed, "beach.jpg")
        assert image["isFavourite"] is True
        assert db_get_album_images("album-id") == [image_id]
        assert _folder_row(library_db, "trip-id") == (renamed, "root-id", 1)
        submitted = client.app.state.executor.submit.call_args.args
        assert ("trip-id", renamed) in submitted[3]

    def test_folder_moved_to_another_parent_keeps_its_subtree(
        self, client, library_db, tmp_path
    ):
        photos = str(tmp_path / "Photos")
        source = os.path.join(photos, "2024")
        destination = os.path.join(photos, "2025")
        trip = os.path.join(source, "Trip")
        day_one = os.path.join(trip, "Day 1")
        os.makedirs(destination)
        db_insert_folders_batch(
            [
                ("root-id", photos, None, 0, False, None),
                ("2024-id", source, "root-id", 0, False, None),
                ("2025-id", destination, "root-id", 0, False, None),
                ("trip-id", trip, "2024-id", 0, True, True),
                ("day-id", day_one, "trip-id", 0, True, True),
            ]
        )
        beach = _index_photo("trip-id", os.path.join(trip, "beach.jpg"))
        sunrise = _index_photo("day-id", os.path.join(day_one, "sunrise.jpg"))
        db_insert_album("album-id", "Trip album")
        db_add_images_to_album("album-id", [beach, sunrise])

        moved = os.path.join(destination, "Trip")
        shutil.move(trip, moved)
        # The watcher syncs the folder that gained the move before the one
        # that lost it.
        for folder_id, folder_path in (("2025-id", destination), ("2024-id", source)):
            response = client.post(
                "/folders/sync-folder",
                json={"folder_path": folder_path, "folder_id": folder_id},
            )
            assert response.status_code == 200

        assert sorted(db_get_album_images("album-id")) == sorted([beach, sunrise])
        beach_image = db_get_image_by_id(beach)
        sunrise_image = db_get_image_by_id(sunrise)
        assert beach_image is not None and sunrise_image is not None
        assert beach_image["path"] == os.path.join(moved, "beach.jpg")
        assert sunrise_image["path"] == os.path.join(moved, "Day 1", "sunrise.jpg")
        assert _folder_row(library_db, "trip-id") == (moved, "2025-id", 1)
        assert _folder_row(library_db, "day-id") == (
            os.path.join(moved, "Day 1"),
            "trip-id",
            1,
        )

    def test_deleted_folder_is_not_matched_to_a_different_one(
        self, client, library_db, tmp_path
    ):
        photos = str(tmp_path / "Photos")
        old = os.path.join(photos, "Old")
        db_insert_folders_batch(
            [
                ("root-id", photos, None, 0, False, None),
                ("old-id", old, "root-id", 0, True, True),
            ]
        )
        image_id = _index_photo("old-id", os.path.join(old, "a.jpg"))

        shutil.rmtree(old)
        # Same file name, different photo: a new folder, not the old one moved.
        os.makedirs(os.path.join(photos, "New"))
        with open(os.path.join(photos, "New", "a.jpg"), "wb") as f:
            f.write(b"a different photo")
        response = client.post(
            "/folders/sync-folder",
            json={"folder_path": photos, "folder_id": "root-id"},
        )

        assert response.status_code == 200
        assert response.json()["data"]["deleted_count"] == 1
        assert response.json()["data"]["added_count"] == 1
        assert db_get_image_by_id(image_id) is None
        assert _folder_row(library_db, "old-id") is None

    def test_hidden_photo_stays_hidden_after_its_folder_is_renamed(
        self, client, library_db, tmp_path
    ):
        photos = str(tmp_path / "Photos")
        trip = os.path.join(photos, "Trip")
        db_insert_folders_batch(
            [
                ("root-id", photos, None, 0, False, None),
                ("trip-id", trip, "root-id", 0, True, True),
            ]
        )
        _index_photo("trip-id", os.path.join(trip, "beach.jpg"))
        hidden = os.path.join(trip, "hidden.jpg")
        with open(hidden, "wb") as f:
            f.write(b"hidden photo")
        db_exclude_image_paths([(hidden, "trip-id")])

        renamed = os.path.join(photos, "Goa Trip 2026")
        os.rename(trip, renamed)
        response = client.post(
            "/folders/sync-folder",
            json={"folder_path": photos, "folder_id": "root-id"},
        )

        assert response.status_code == 200
        conn = sqlite3.connect(library_db)
        try:
            excluded = [
                row[0] for row in conn.execute("SELECT path FROM excluded_image_paths")
            ]
        finally:
            conn.close()
        assert excluded == [os.path.normcase(os.path.join(renamed, "hidden.jpg"))]

    def test_folder_with_an_unknown_file_size_is_not_matched(
        self, client, library_db, tmp_path
    ):
        photos = str(tmp_path / "Photos")
        trip = os.path.join(photos, "Trip")
        db_insert_folders_batch(
            [
                ("root-id", photos, None, 0, False, None),
                ("trip-id", trip, "root-id", 0, True, True),
            ]
        )
        image_id = _index_photo("trip-id", os.path.join(trip, "beach.jpg"))
        conn = sqlite3.connect(library_db)
        conn.execute("UPDATE images SET metadata = '{}' WHERE id = ?", (image_id,))
        conn.commit()
        conn.close()

        os.rename(trip, os.path.join(photos, "Goa Trip 2026"))
        response = client.post(
            "/folders/sync-folder",
            json={"folder_path": photos, "folder_id": "root-id"},
        )

        assert response.status_code == 200
        assert response.json()["data"]["deleted_count"] == 1
        assert db_get_image_by_id(image_id) is None

    def test_stale_folder_path_is_rejected(
        self, client: TestClient, library_db: str, tmp_path: Path
    ) -> None:
        photos = str(tmp_path / "Photos")
        trip = os.path.join(photos, "Trip")
        day_one = os.path.join(trip, "Day 1")
        db_insert_folders_batch(
            [
                ("root-id", photos, None, 0, False, None),
                ("trip-id", trip, "root-id", 0, True, True),
                ("day-id", day_one, "trip-id", 0, True, True),
            ]
        )
        image_id = _index_photo("day-id", os.path.join(day_one, "sunrise.jpg"))

        os.rename(trip, os.path.join(photos, "Goa Trip 2026"))
        response = client.post(
            "/folders/sync-folder",
            json={"folder_path": photos, "folder_id": "root-id"},
        )
        assert response.status_code == 200

        # A new folder at the old path, synced with the moved folder's id
        os.makedirs(trip)
        response = client.post(
            "/folders/sync-folder",
            json={"folder_path": trip, "folder_id": "trip-id"},
        )

        assert response.status_code == 409
        assert db_get_image_by_id(image_id) is not None
        assert _folder_row(library_db, "day-id") is not None

    def test_folder_moved_into_a_new_folder_keeps_its_rows(
        self, client: TestClient, library_db: str, tmp_path: Path
    ) -> None:
        photos = str(tmp_path / "Photos")
        old = os.path.join(photos, "Old")
        day_one = os.path.join(old, "Day 1")
        os.makedirs(day_one)
        db_insert_folders_batch(
            [
                ("root-id", photos, None, 0, False, None),
                ("old-id", old, "root-id", 0, True, True),
                ("day-id", day_one, "old-id", 0, True, True),
            ]
        )
        image_id = _index_photo("old-id", os.path.join(old, "a.jpg"))
        db_toggle_image_favourite_status(image_id)

        # Made and filled before the watcher saw the new folder
        new = os.path.join(photos, "New")
        os.makedirs(new)
        moved = os.path.join(new, "Old")
        shutil.move(old, moved)
        day_two = os.path.join(moved, "Day 2")
        os.makedirs(day_two)
        response = client.post(
            "/folders/sync-folder",
            json={"folder_path": photos, "folder_id": "root-id"},
        )

        assert response.status_code == 200
        assert response.json()["data"]["deleted_count"] == 0
        assert sorted(response.json()["data"]["added_folders"]) == [new, day_two]
        image = db_get_image_by_id(image_id)
        assert image is not None, "the moved folder's photo was deleted"
        assert image["path"] == os.path.join(moved, "a.jpg")
        assert image["isFavourite"] is True
        conn = sqlite3.connect(library_db)
        try:
            (new_id,) = conn.execute(
                "SELECT folder_id FROM folders WHERE folder_path = ?", (new,)
            ).fetchone()
        finally:
            conn.close()
        assert _folder_row(library_db, "old-id") == (moved, new_id, 1)
        assert _folder_row(library_db, "day-id") == (
            os.path.join(moved, "Day 1"),
            "old-id",
            1,
        )
        conn = sqlite3.connect(library_db)
        try:
            (day_two_parent,) = conn.execute(
                "SELECT parent_folder_id FROM folders WHERE folder_path = ?",
                (day_two,),
            ).fetchone()
        finally:
            conn.close()
        assert day_two_parent == "old-id"
        submitted = client.app.state.executor.submit.call_args.args
        assert ("old-id", moved) in submitted[3]

    def test_syncs_run_one_at_a_time(
        self, client: TestClient, library_db: str, tmp_path: Path
    ) -> None:
        photos = str(tmp_path / "Photos")
        os.makedirs(photos)
        db_insert_folders_batch([("root-id", photos, None, 0, False, None)])

        responses = []
        sync = threading.Thread(
            target=lambda: responses.append(
                client.post(
                    "/folders/sync-folder",
                    json={"folder_path": photos, "folder_id": "root-id"},
                )
            )
        )
        with _sync_folder_lock:
            sync.start()
            sync.join(timeout=0.5)
            assert sync.is_alive(), "a sync ran while another one was running"
        sync.join(timeout=10)

        assert responses[0].status_code == 200

    def test_folder_moved_onto_a_path_another_move_took_is_not_matched(
        self, client: TestClient, library_db: str, tmp_path: Path
    ) -> None:
        photos = str(tmp_path / "Photos")
        a = os.path.join(photos, "A")
        b = os.path.join(photos, "B")
        os.makedirs(os.path.join(a, "Y"))
        db_insert_folders_batch(
            [
                ("root-id", photos, None, 0, False, None),
                ("a-id", a, "root-id", 0, True, True),
                ("a-y-id", os.path.join(a, "Y"), "a-id", 0, True, True),
                ("b-id", b, "root-id", 0, True, True),
            ]
        )
        kept = _index_photo("a-id", os.path.join(a, "a.jpg"))
        _index_photo("b-id", os.path.join(b, "b.jpg"))

        # A is renamed to X, its empty Y removed, and B moved to where Y was.
        # Moving A takes the X/Y path with A's own Y row.
        x = os.path.join(photos, "X")
        os.rename(a, x)
        os.rmdir(os.path.join(x, "Y"))
        shutil.move(b, os.path.join(x, "Y"))
        response = client.post(
            "/folders/sync-folder",
            json={"folder_path": photos, "folder_id": "root-id"},
        )

        assert response.status_code == 200
        kept_image = db_get_image_by_id(kept)
        assert kept_image is not None
        assert kept_image["path"] == os.path.join(x, "a.jpg")
        assert _folder_row(library_db, "a-y-id") == (
            os.path.join(x, "Y"),
            "a-id",
            1,
        )
        assert _folder_row(library_db, "b-id") is None
        submitted = client.app.state.executor.submit.call_args.args
        assert ("a-y-id", os.path.join(x, "Y")) in submitted[3]
