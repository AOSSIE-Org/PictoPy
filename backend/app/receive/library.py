"""
What is already on this computer, so a phone does not have to send it again.

Only ever reads. Nothing is stored about a file, so nothing can become outdated.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from functools import lru_cache
from typing import Any, Dict, Iterator, List, Set, Tuple

from app.database.folders import db_get_all_folder_ids
from app.database.images import (
    db_get_excluded_image_paths,
    db_get_image_sync_state_by_folder_ids,
)
from app.database.videos import (
    db_get_excluded_video_paths,
    db_get_video_index_by_folder_ids,
)
from app.logging.setup_logging import get_logger
from app.receive.storage import (
    receive_storage_fingerprint,
    receive_storage_saved_files,
)
from app.utils.images import image_util_parse_metadata

logger = get_logger(__name__)

# One file is read at a time. A phone that gave up waiting asks again, and a
# large video would otherwise be read twice at once.
_lock = threading.Lock()


def receive_library_removed_paths() -> Set[str]:
    """
    Paths of files the user removed from the library but kept.

    The library skips these forever, so a new file must not get one of them.
    """
    try:
        return db_get_excluded_image_paths() | db_get_excluded_video_paths()
    except sqlite3.Error as error:
        # Better a photo that the library hides than one that is not saved.
        logger.error(f"Could not look for photos that were removed: {error}")
        return set()


def _indexed_files() -> Iterator[Tuple[str, Any]]:
    """Every photo and video in the library, with the size stored for it."""
    folder_ids = db_get_all_folder_ids()
    for path, photo in db_get_image_sync_state_by_folder_ids(folder_ids).items():
        yield path, photo["file_size"]
    for path, _, metadata in db_get_video_index_by_folder_ids(folder_ids):
        yield path, image_util_parse_metadata(metadata).get("file_size")


# Once per session, because the phone asks about its files one by one.
@lru_cache(maxsize=1)
def _paths_by_size(session_id: str) -> Dict[int, List[str]]:
    """
    The library, plus received files it has not picked up yet.

    Without a file the user removed: sending it again brings it back.
    """
    paths: Dict[int, List[str]] = {}
    removed = receive_library_removed_paths()
    for path, size in receive_storage_saved_files():
        if os.path.normcase(os.path.abspath(path)) not in removed:
            paths.setdefault(size, []).append(path)
    try:
        for path, stored_size in _indexed_files():
            if isinstance(stored_size, int):
                paths.setdefault(stored_size, []).append(path)
    except sqlite3.Error as error:
        # At worst, the user gets a photo twice.
        logger.error(f"Could not look for photos that are already here: {error}")
    return paths


def _version(found: os.stat_result) -> Tuple[int, ...]:
    """Changes with the file, also if a new one has the same size and date."""
    return (
        found.st_dev,
        found.st_ino,
        found.st_size,
        found.st_mtime_ns,
        found.st_ctime_ns,
    )


@lru_cache(maxsize=10_000)
def _fingerprint(path: str, version: Tuple[int, ...]) -> str:
    """Remembered for as long as the file stays the same."""
    with open(path, "rb") as file:
        return receive_storage_fingerprint(file)


def receive_library_has(session_id: str, fingerprint: str, size: int) -> bool:
    """
    Whether exactly this file is already here.

    Reads only the files that have the same size, which is rarely more than one.
    """
    with _lock:
        for path in _paths_by_size(session_id).get(size, []):
            try:
                found = os.stat(path)
                if (
                    found.st_size == size
                    and _fingerprint(path, _version(found)) == fingerprint
                ):
                    return True
            except OSError:
                # Deleted, or on a drive that is not connected.
                continue
    return False


def receive_library_forget() -> None:
    """Free the memory that looking took, about 26 MB for 100,000 photos."""
    _paths_by_size.cache_clear()
    _fingerprint.cache_clear()
