import os
from typing import Dict, List, Optional, Tuple

from app.database.folders import (
    INDEXING_IN_PROGRESS,
    INDEXING_INTERRUPTED,
    INDEXING_NOT_STARTED,
    db_get_all_folder_details,
    db_update_folder_modified_time,
)
from app.logging.setup_logging import get_logger
from app.utils.folders import (
    folder_util_add_multiple_folder_trees,
    folder_util_delete_obsolete_folders,
    folder_util_get_filesystem_direct_child_folders,
)

logger = get_logger(__name__)


def folder_util_get_modified_time(folder_path: str) -> Optional[int]:
    """
    Read a folder's modified time. Read it before listing the folder, so that a
    subfolder created after the listing still makes the stored time differ.
    """
    try:
        return int(os.path.getmtime(folder_path))
    except OSError:
        return None


def folder_util_sync_tracked_folders() -> List[Tuple[str, str, bool]]:
    """
    Compare the tracked folders with the disk, after a time when nothing was
    watching them.

    Returns:
        List of (folder_path, folder_id, recursive) for the folders to rescan.
        Folders that cannot be read, such as those on an unplugged drive, are
        left out so that a rescan cannot mistake their photos for deleted.
    """
    folders = {row[0]: row for row in db_get_all_folder_details()}
    known_paths = {os.path.normcase(row[1]) for row in folders.values()}
    children: Dict[Optional[str], List[Tuple[str, str]]] = {}
    for folder_id, folder_path, parent_id, *_ in folders.values():
        children.setdefault(parent_id, []).append((folder_id, folder_path))

    # An import that never finished covers its whole tree, and is not this
    # function's to complete. Subfolders found by a sync stay 'not_started'.
    unfinished = tuple(
        os.path.join(os.path.normcase(path), "")
        for _, path, parent_id, _, _, _, status, *_ in folders.values()
        if status in (INDEXING_IN_PROGRESS, INDEXING_INTERRUPTED)
        or (status == INDEXING_NOT_STARTED and parent_id not in folders)
    )

    to_rescan: List[Tuple[str, str, bool]] = []
    for folder_id, row in folders.items():
        _, folder_path, parent_id, last_modified, *_ = row
        if os.path.join(os.path.normcase(folder_path), "").startswith(unfinished):
            continue

        # Without traversal access every child looks deleted.
        if not os.access(folder_path, os.R_OK | os.X_OK):
            logger.warning(f"Not syncing inaccessible folder {folder_path}")
            continue

        try:
            modified = int(os.path.getmtime(folder_path))
            is_empty = not os.listdir(folder_path)
        except OSError as e:
            logger.warning(f"Not syncing unavailable folder {folder_path}: {e}")
            continue
        # The mount point of an unplugged drive can stay behind, empty.
        if is_empty and parent_id not in folders:
            logger.warning(f"Not syncing empty folder {folder_path}")
            continue

        subfolders = children.get(folder_id, [])
        folder_util_delete_obsolete_folders(
            subfolders, {path for _, path in subfolders if not os.path.lexists(path)}
        )
        # Only a changed folder can hold a new subfolder. Without this check, a
        # subfolder the user removed from the library would return every time.
        if modified != last_modified:
            new_folders = {
                path
                for path in folder_util_get_filesystem_direct_child_folders(folder_path)
                if os.path.normcase(path) not in known_paths
            }
            _, added = folder_util_add_multiple_folder_trees(new_folders, folder_id)
            to_rescan.extend((path, added_id, False) for added_id, path in added)
            # Left as it was after a failure, so the next startup tries again.
            if new_folders <= {path for _, path in added}:
                db_update_folder_modified_time(folder_id, modified)
        to_rescan.append((folder_path, folder_id, False))

    return to_rescan
