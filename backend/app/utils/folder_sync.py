from typing import List, Tuple

from app.database.folders import db_get_all_folder_details


def folder_util_sync_tracked_folders() -> List[Tuple[str, str, bool]]:
    """
    Compare the tracked folders with the disk, after a time when nothing was
    watching them.

    Returns:
        List of (folder_path, folder_id, recursive) for the folders to rescan.
    """
    folders = {row[0]: row for row in db_get_all_folder_details()}

    to_rescan: List[Tuple[str, str, bool]] = []
    for folder_id, row in folders.items():
        folder_path = row[1]
        to_rescan.append((folder_path, folder_id, False))

    return to_rescan
