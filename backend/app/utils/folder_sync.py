import os
from typing import Dict, List, Optional, Tuple

from app.database.folders import (
    INDEXING_IN_PROGRESS,
    INDEXING_INTERRUPTED,
    INDEXING_NOT_STARTED,
    db_get_all_folder_details,
)
from app.logging.setup_logging import get_logger
from app.utils.folders import folder_util_delete_obsolete_folders

logger = get_logger(__name__)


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
        _, folder_path, parent_id, *_ = row
        if os.path.join(os.path.normcase(folder_path), "").startswith(unfinished):
            continue

        try:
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
        to_rescan.append((folder_path, folder_id, False))

    return to_rescan
