import uuid
import os
from typing import Dict, List, Optional, Tuple

from fastapi import HTTPException, status
from app.database.folders import (
    FolderData,
    FolderMap,
    db_get_folder_ids_by_path_prefix,
    db_insert_folders_batch,
    db_update_folder_parent_ids,
    db_update_parent_ids_for_subtree,
    db_delete_folders_batch,
)
from app.schemas.folders import ErrorResponse
from app.logging.setup_logging import get_logger

logger = get_logger(__name__)


def folder_util_add_folder_tree(
    root_path: str,
    parent_folder_id: Optional[str] = None,
    AI_Tagging: bool = False,
    taggingCompleted: Optional[bool] = None,
) -> Tuple[str, FolderMap]:
    """
    Recursively collect folder data and insert new folders in a single database transaction.
    Existing registered folders in the subtree are preserved with their existing IDs and
    settings, and re-linked to their immediate parent.
    Returns the root folder's UUID and the folder map of newly added folders.
    """
    abs_root_path = os.path.abspath(root_path)
    existing_by_path: Dict[str, str] = {
        folder_path: folder_id
        for folder_id, folder_path in db_get_folder_ids_by_path_prefix(abs_root_path)
    }

    folders_data: List[FolderData] = []
    folder_map: FolderMap = {}  # Maps newly added path to (folder_id, parent_id)
    resolved_ids: Dict[str, str] = {}
    reparent_updates: List[Tuple[str, Optional[str]]] = []

    for dirpath, _, _ in os.walk(abs_root_path, topdown=True):
        dirpath = os.path.abspath(dirpath)

        if dirpath == abs_root_path:
            parent_id = parent_folder_id
        else:
            parent_path = os.path.dirname(dirpath)
            parent_id = resolved_ids.get(parent_path)

        existing_id = existing_by_path.get(dirpath)
        if existing_id is not None:
            resolved_ids[dirpath] = existing_id
            if parent_id is not None:
                reparent_updates.append((existing_id, parent_id))
            continue

        this_folder_id = str(uuid.uuid4())
        resolved_ids[dirpath] = this_folder_id
        folder_map[dirpath] = (this_folder_id, parent_id)

        # Time is in Unix format
        last_modified_time = int(os.path.getmtime(dirpath))

        # Add to batch data - always set parent_id to NULL initially
        folders_data.append(
            (
                this_folder_id,
                dirpath,
                None,  # parent_folder_id is always NULL initially
                last_modified_time,
                AI_Tagging,
                taggingCompleted,
            )
        )

    if folders_data:
        db_insert_folders_batch(folders_data)

    if reparent_updates:
        db_update_folder_parent_ids(reparent_updates)

    return resolved_ids[abs_root_path], folder_map


def folder_util_get_filesystem_direct_child_folders(folder_path: str) -> List[str]:
    """
    Get all direct child directories from the filesystem.

    Args:
        folder_path: Path to the parent folder

    Returns:
        List of absolute paths to direct child directories

    Raises:
        HTTPException: If permission denied or other filesystem errors
    """
    try:
        filesystem_folders = []
        for item in os.listdir(folder_path):
            item_path = os.path.join(folder_path, item)
            if os.path.isdir(item_path):
                filesystem_folders.append(os.path.abspath(item_path))
        return filesystem_folders
    except PermissionError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ErrorResponse(
                success=False,
                error="Permission denied",
                message=f"No permission to read folder '{folder_path}'",
            ).model_dump(),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=ErrorResponse(
                success=False,
                error="Filesystem error",
                message=f"Error reading folder '{folder_path}': {str(e)}",
            ).model_dump(),
        )


def folder_util_delete_obsolete_folders(
    db_child_folders: List[Tuple[str, str]], folders_to_delete: set
) -> Tuple[int, List[str]]:
    """
    Delete folders from the database that are no longer present in the filesystem.

    Args:
        db_child_folders: List of (folder_id, folder_path) tuples from database
        folders_to_delete: Set of folder paths to delete

    Returns:
        Tuple of (deleted_count, deleted_folders_list)
    """
    if not folders_to_delete:
        return 0, []

    # Never delete a registered folder whose path still exists on disk
    # (e.g. a deeper descendant linked via nearest-ancestor lookup).
    obsolete_folders = [
        (folder_id, folder_path)
        for folder_id, folder_path in db_child_folders
        if folder_path in folders_to_delete and not os.path.isdir(folder_path)
    ]

    if not obsolete_folders:
        return 0, []

    folder_ids_to_delete = [folder_id for folder_id, _ in obsolete_folders]
    deleted_paths = [folder_path for _, folder_path in obsolete_folders]
    deleted_count = db_delete_folders_batch(folder_ids_to_delete)
    return deleted_count, deleted_paths


def folder_util_add_multiple_folder_trees(
    folders_to_add: set, parent_folder_id: str
) -> Tuple[int, List[Tuple[str, str]]]:
    """
    Add multiple folder trees with same parent to the database.

    Args:
        folders_to_add: Set of folder paths to add
        parent_folder_id: ID of the parent folder

    Returns:
        Tuple of (added_count, added_folders_list) where added_folders_list contains (folder_id, folder_path) tuples
    """
    if not folders_to_add:
        return 0, []

    added_folders = []  # List of (folder_id, folder_path) tuples
    added_count = 0

    for folder_path in folders_to_add:
        try:
            # Add each new folder tree (including its subdirectories)
            root_folder_id, folder_map = folder_util_add_folder_tree(
                root_path=folder_path,
                parent_folder_id=parent_folder_id,
                AI_Tagging=False,  # Default to False for new folders
                taggingCompleted=False,
            )

            # Update parent IDs for the new folder tree
            db_update_parent_ids_for_subtree(folder_path, folder_map)

            # Add all folders from the folder_map as (folder_id, folder_path) tuples
            for folder_path_in_map, (folder_id_in_map, _) in folder_map.items():
                added_folders.append((folder_id_in_map, folder_path_in_map))

            added_count += len(folder_map)  # Count all folders in the tree

        except Exception as e:
            # Log the error but continue with other folders
            logger.error(f"Error adding folder {folder_path}: {e}")

    return added_count, added_folders
