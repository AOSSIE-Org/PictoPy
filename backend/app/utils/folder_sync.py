import os
from typing import List, Tuple

from app.database.folders import db_get_all_folder_details
from app.logging.setup_logging import get_logger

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

    to_rescan: List[Tuple[str, str, bool]] = []
    for folder_id, row in folders.items():
        _, folder_path, parent_id, *_ = row
        try:
            is_empty = not os.listdir(folder_path)
        except OSError as e:
            logger.warning(f"Not syncing unavailable folder {folder_path}: {e}")
            continue
        # The mount point of an unplugged drive can stay behind, empty.
        if is_empty and parent_id not in folders:
            logger.warning(f"Not syncing empty folder {folder_path}")
            continue

        to_rescan.append((folder_path, folder_id, False))

    return to_rescan
