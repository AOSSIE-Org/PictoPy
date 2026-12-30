import os
import threading
import time
import logging
from typing import List, Tuple, Dict, Optional
from watchfiles import watch, Change
import httpx
from app.database.folders import db_get_all_folders_with_ids
from app.config.settings import PRIMARY_BACKEND_URL
from app.logging.setup_logging import get_sync_logger
from app.utils.folder_presence import (
    folder_util_find_deleted,
    folder_util_is_same_or_inside,
    folder_util_record_volumes,
)

# Configure third-party loggers
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("watchfiles").setLevel(logging.WARNING)  # Silence watchfiles logger
logging.getLogger("watchfiles.main").setLevel(
    logging.WARNING
)  # Silence watchfiles.main logger

logger = get_sync_logger(__name__)

FolderIdPath = Tuple[str, str]

# A folder moved away (Explorer's Delete sends it to the Recycle Bin) produces
# no events at all, so watched folders are also checked on this interval.
FOLDER_EXISTENCE_CHECK_INTERVAL = 10.0
# How long watch() waits for events before yielding an empty set, which is
# what lets the existence check run while nothing is changing.
WATCH_TIMEOUT_MS = 5000
# The backend is spawned alongside this service and takes a while to bind, so
# the startup cleanup retries on this interval.
CLEANUP_RETRY_INTERVAL = 5.0
STOP_TIMEOUT = 5.0

# Global variables to track watcher state
watcher_thread: Optional[threading.Thread] = None
stop_event = threading.Event()
watched_folders: List[FolderIdPath] = []
folder_id_map: Dict[str, str] = {}
# Re-entrant because restart holds it while calling stop and start; the
# backend's restart request and the watcher's own restart can overlap.
_lifecycle_lock = threading.RLock()
# Bumped by every start and stop, so a restart or cleanup queued before one of
# them can tell that it is out of date.
_lifecycle_generation = 0


def watcher_util_find_deleted_folder_ids() -> List[str]:
    """Return the IDs of library folders that are confirmed deleted from disk."""
    folder_ids = {path: folder_id for folder_id, path in db_get_all_folders_with_ids()}
    return [folder_ids[path] for path in folder_util_find_deleted(list(folder_ids))]


def watcher_util_remove_deleted_folders() -> bool:
    """
    Remove folders that were deleted from disk from the library.

    Reads the library again on every call, so a failed removal is retried by the
    next check and a folder restored in the meantime is left alone.

    Returns:
        True if folders were removed and the watcher needs restarting
    """
    if not watcher_util_find_deleted_folder_ids():
        return False
    if not watcher_util_is_backend_ready():
        logger.info("Backend not ready, will retry removing deleted folders")
        return False

    # Checked again because waiting for the backend can take a few seconds.
    deleted_folder_ids = watcher_util_find_deleted_folder_ids()
    if not deleted_folder_ids:
        return False
    logger.info(f"Removing {len(deleted_folder_ids)} folders deleted from disk")
    return watcher_util_call_delete_folders_api(deleted_folder_ids)


def watcher_util_get_root_folder_paths(folders: List[FolderIdPath]) -> List[str]:
    """
    Return the paths of folders that are not inside another of the given folders.

    The watch is recursive, so the roots alone cover every subfolder. Watching a
    subfolder separately holds a handle open on it, and on Windows that stops its
    parent from being moved or sent to the Recycle Bin.
    """
    roots: List[str] = []
    for path in sorted({os.path.abspath(p) for _, p in folders}, key=len):
        if not any(folder_util_is_same_or_inside(path, root) for root in roots):
            roots.append(path)
    return roots


def watcher_util_handle_file_changes(changes: set) -> bool:
    """
    Handle file changes detected by watchfiles.

    Args:
        changes: Set of (change_type, file_path) tuples

    Returns:
        True if folders were removed and the watcher needs restarting
    """
    affected_folders = {}  # folder_path -> folder_id mapping
    saw_deletion = False

    for change, file_path in changes:
        if change == Change.deleted:
            saw_deletion = True

        closest_folder = watcher_util_find_closest_parent_folder(
            file_path, watched_folders
        )
        if closest_folder:
            folder_id, folder_path = closest_folder
            affected_folders[folder_path] = folder_id

    synced = False
    for folder_path, folder_id in affected_folders.items():
        # Syncing a folder that is no longer on disk can only fail.
        if os.path.isdir(folder_path):
            watcher_util_call_sync_folder_api(folder_id, folder_path)
            synced = True

    if synced:
        # A sync adds new subfolders without restarting the watcher, and one that
        # was never recorded would later keep its deleted parent in the library.
        folder_util_record_volumes([p for _, p in db_get_all_folders_with_ids()])

    # Windows never reports a watched folder's own deletion, only that of its
    # contents, so look for vanished folders whenever anything is deleted.
    return saw_deletion and watcher_util_remove_deleted_folders()


def watcher_util_find_closest_parent_folder(
    file_path: str, watched_folders: List[FolderIdPath]
) -> Optional[Tuple[str, str]]:
    """
    Find the closest parent folder for a given file path from the watched folders.

    Args:
        file_path: Path to the file that changed
        watched_folders: List of (folder_id, folder_path) tuples

    Returns:
        Tuple of (folder_id, folder_path) if found, None otherwise
    """
    # Normalize the file path
    file_path = os.path.abspath(file_path)

    best_match = None
    longest_match_length = 0

    for folder_id, folder_path in watched_folders:
        # Normalize the folder path
        folder_path = os.path.abspath(folder_path)

        # Check if this folder is a parent of the file
        if file_path.startswith(folder_path):
            # Ensure it's a proper parent (not just a prefix)
            if file_path == folder_path or file_path[len(folder_path)] == os.sep:
                # Choose the longest matching path (closest parent)
                if len(folder_path) > longest_match_length:
                    longest_match_length = len(folder_path)
                    best_match = (folder_id, folder_path)

    return best_match


def watcher_util_call_sync_folder_api(folder_id: str, folder_path: str) -> None:
    """
    Call the primary backend's sync-folder API endpoint.

    Args:
        folder_id: ID of the folder to sync
        folder_path: Path of the folder to sync
    """
    try:
        url = f"{PRIMARY_BACKEND_URL}/folders/sync-folder"
        payload = {"folder_path": folder_path, "folder_id": folder_id}

        with httpx.Client(timeout=30.0) as client:
            response = client.request("POST", url, json=payload)

            if response.status_code == 200:
                logger.info(
                    f"Successfully synced folder {folder_path} (ID: {folder_id})"
                )
            else:
                logger.error(
                    f"Failed to sync folder {folder_path}. Status: {response.status_code}, Response: {response.text}"
                )

    except httpx.RequestError as e:
        logger.error(f"Network error while syncing folder {folder_path}: {e}")
    except Exception as e:
        logger.error(f"Unexpected error while syncing folder {folder_path}: {e}")


def watcher_util_call_delete_folders_api(folder_ids: List[str]) -> bool:
    """
    Call the primary backend's delete-folders API endpoint.

    Args:
        folder_ids: List of folder IDs to delete

    Returns:
        True if the backend deleted the folders, False otherwise
    """
    try:
        url = f"{PRIMARY_BACKEND_URL}/folders/delete-folders"
        payload = {"folder_ids": folder_ids}

        with httpx.Client(timeout=30.0) as client:
            response = client.request("DELETE", url, json=payload)

            if response.status_code == 200:
                logger.info(f"Successfully deleted folders with IDs: {folder_ids}")
                return True
            logger.error(
                f"Failed to delete folders. Status: {response.status_code}, Response: {response.text}"
            )

    except httpx.RequestError as e:
        logger.error(f"Network error while deleting folders {folder_ids}: {e}")
    except Exception as e:
        logger.error(f"Unexpected error while deleting folders {folder_ids}: {e}")
    return False


def watcher_util_is_backend_ready() -> bool:
    """Check whether the primary backend answers its health check."""
    try:
        response = httpx.get(f"{PRIMARY_BACKEND_URL}/health", timeout=2.0)
        return response.status_code == 200
    except httpx.RequestError:
        return False


def watcher_util_startup_cleanup(generation: int) -> None:
    """
    Remove folders deleted while the watcher was not running.

    Runs in its own thread and retries until nothing is left to remove, or until
    the watcher is started or stopped again.
    """
    while generation == _lifecycle_generation:
        if watcher_util_remove_deleted_folders():
            return
        if not watcher_util_find_deleted_folder_ids():
            return
        time.sleep(CLEANUP_RETRY_INTERVAL)


def watcher_util_restart_if_current(generation: int) -> None:
    """Restart the watcher unless it was started or stopped in the meantime."""
    with _lifecycle_lock:
        if generation == _lifecycle_generation:
            watcher_util_restart_folder_watcher()


def watcher_util_schedule_restart(generation: int) -> None:
    """
    Restart the watcher from a new thread.

    The watcher thread cannot restart itself, because stopping the watcher joins
    the watcher thread and a thread cannot join itself.
    """
    threading.Thread(
        target=watcher_util_restart_if_current,
        args=(generation,),
        name="watcher-restart",
        daemon=True,
    ).start()


def watcher_util_watcher_worker(
    folder_paths: List[str], stop_event: threading.Event, generation: int
) -> None:
    """
    Worker function that runs the file watcher in a background thread.

    Args:
        folder_paths: List of folder paths to watch
        stop_event: Set to stop this worker
        generation: Lifecycle generation this worker was started in
    """
    restart_needed = False
    try:
        logger.info(f"Starting watcher for {len(folder_paths)} folders")

        logger.debug(f"Watching folders: {folder_paths}")
        last_existence_check = time.monotonic()
        for changes in watch(
            *folder_paths,
            stop_event=stop_event,
            recursive=True,
            debug=False,
            rust_timeout=WATCH_TIMEOUT_MS,
            yield_on_timeout=True,
        ):
            if stop_event.is_set():
                logger.info("Stop event detected in watcher loop")
                break

            if changes:
                # Log changes at debug level before processing
                if logger.isEnabledFor(10):  # DEBUG level is 10
                    from app.utils.watcher_helpers import format_debug_changes

                    logger.debug(
                        "Detailed changes:\n %s", format_debug_changes(changes)
                    )

                restart_needed = watcher_util_handle_file_changes(changes)

            now = time.monotonic()
            if (
                not restart_needed
                and now - last_existence_check >= FOLDER_EXISTENCE_CHECK_INTERVAL
            ):
                last_existence_check = now
                restart_needed = watcher_util_remove_deleted_folders()

            if restart_needed:
                break
    except Exception as e:
        logger.error(f"Error in watcher worker: {e}")
    finally:
        logger.info("Watcher stopped")

    if restart_needed:
        watcher_util_schedule_restart(generation)


def watcher_util_get_existing_folders(
    folders: List[FolderIdPath],
) -> List[FolderIdPath]:
    """
    Filter folders to only include those that exist in the filesystem.

    Args:
        folders: List of (folder_id, folder_path) tuples

    Returns:
        List of existing folders
    """
    existing_folders = []
    for folder_id, folder_path in folders:
        if os.path.exists(folder_path) and os.path.isdir(folder_path):
            existing_folders.append((folder_id, folder_path))
        else:
            logger.warning(f"Folder does not exist: {folder_path}")
    return existing_folders


def watcher_util_is_watcher_running() -> bool:
    """Check if the watcher thread is running."""
    return watcher_thread is not None and watcher_thread.is_alive()


def watcher_util_start_folder_watcher() -> bool:
    """
    Initialize and start the folder watcher with folders from the database.

    Returns:
        True if watcher started successfully, False otherwise
    """
    global watcher_thread, watched_folders, folder_id_map
    global stop_event, _lifecycle_generation

    with _lifecycle_lock:
        if watcher_util_is_watcher_running():
            logger.info("Watcher is already running.")
            return False
        _lifecycle_generation += 1

        logger.info("Initializing folder watcher...")
        logger.debug("Debug logging is enabled")

        try:
            # Simple synchronous database call
            folders = db_get_all_folders_with_ids()
            if not folders:
                logger.info("No folders found in database")
                return False

            logger.info(f"Found {len(folders)} folders in database")

            folder_util_record_volumes([folder_path for _, folder_path in folders])

            # Folders deleted while the watcher was not running produced no
            # events, so they are only caught here.
            threading.Thread(
                target=watcher_util_startup_cleanup,
                args=(_lifecycle_generation,),
                name="watcher-startup-cleanup",
                daemon=True,
            ).start()

            # Simple synchronous file system checks
            existing_folders = watcher_util_get_existing_folders(folders)
            if not existing_folders:
                logger.info("No existing folders to watch")
                return False

            watched_folders = existing_folders
            folder_id_map = {
                folder_path: folder_id for folder_id, folder_path in existing_folders
            }

            folder_paths = watcher_util_get_root_folder_paths(existing_folders)

            logger.info(
                f"Starting to watch {len(existing_folders)} folders "
                f"under {len(folder_paths)} root(s):"
            )
            for folder_id, folder_path in existing_folders:
                logger.info(f"  - {folder_path} (ID: {folder_id})")

            # A new event per worker, so that one still finishing a request after
            # a timed-out stop cannot be revived by this start.
            stop_event = threading.Event()
            watcher_thread = threading.Thread(
                target=watcher_util_watcher_worker,
                args=(folder_paths, stop_event, _lifecycle_generation),
                daemon=True,  # Dies when main program exits
            )
            watcher_thread.start()

            logger.info("Folder watcher started successfully")
            return True

        except Exception as e:
            logger.error(f"Error starting folder watcher: {e}")
            return False


def watcher_util_stop_folder_watcher() -> None:
    """Stop the folder watcher."""
    global watcher_thread, watched_folders, folder_id_map, _lifecycle_generation

    with _lifecycle_lock:
        # Also when nothing is running, to cancel a restart that is still queued
        _lifecycle_generation += 1
        thread = watcher_thread
        if thread is None or not thread.is_alive():
            logger.info("Watcher is not running")
            return

        try:
            logger.info("Stopping folder watcher...")

            # Signal the watcher to stop
            stop_event.set()

            # Wait for thread to finish
            thread.join(timeout=STOP_TIMEOUT)

            if thread.is_alive():
                logger.warning("Warning: Watcher thread did not stop gracefully")
            else:
                logger.info("Watcher stopped successfully")

        except Exception as e:
            logger.error(f"Error stopping watcher: {e}")
        finally:
            watcher_thread = None
            # Clear state
            watched_folders = []
            folder_id_map = {}


def watcher_util_restart_folder_watcher() -> bool:
    """
    Restart the folder watcher by stopping the current one and starting fresh.

    Returns:
        True if restart was successful, False otherwise
    """
    with _lifecycle_lock:
        logger.info("Restarting folder watcher...")
        watcher_util_stop_folder_watcher()
        return watcher_util_start_folder_watcher()


def watcher_util_get_watcher_info() -> dict:
    """Get information about the current watcher state."""
    return {
        "is_running": watcher_util_is_watcher_running(),
        "folders_count": len(watched_folders),
        "thread_alive": watcher_thread.is_alive() if watcher_thread else False,
        "thread_id": watcher_thread.ident if watcher_thread else None,
        "watched_folders": [
            {"id": folder_id, "path": folder_path}
            for folder_id, folder_path in watched_folders
        ],
    }


def watcher_util_wait_for_watcher() -> None:
    """
    Wait for the watcher to finish (useful for keeping the program running).
    """
    if watcher_thread and watcher_thread.is_alive():
        try:
            watcher_thread.join()  # Wait indefinitely
        except KeyboardInterrupt:
            logger.info("Interrupted by user")
            watcher_util_stop_folder_watcher()
    else:
        logger.info("No watcher thread to wait for")


# Simple usage examples
def main():
    """Simple example of how to use the folder watcher."""
    logger.info("Starting folder watcher example...")

    success = watcher_util_start_folder_watcher()
    if success:
        logger.info("Watcher started, will run for 10 seconds...")
        try:
            time.sleep(10)  # Just sleep - no async complexity!
        except KeyboardInterrupt:
            logger.info("Interrupted by user")
        finally:
            watcher_util_stop_folder_watcher()
    else:
        logger.error("Failed to start watcher")

    logger.info("Example finished")
