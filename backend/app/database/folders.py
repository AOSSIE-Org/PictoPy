import sqlite3
import os
import uuid
from typing import List, Tuple, Dict, Optional
from app.config.settings import DATABASE_PATH
from app.database.images import SQLITE_ID_CHUNK
from app.logging.setup_logging import get_logger

# Initialize logger
logger = get_logger(__name__)

# Type definitions
FolderId = str
FolderPath = str
FolderData = Tuple[FolderId, FolderPath, Optional[FolderId], int, bool, Optional[bool]]
FolderMap = Dict[FolderPath, Tuple[FolderId, Optional[FolderId]]]
FolderIdPath = Tuple[FolderId, str]

# indexing_status vocabulary. Only 'in_progress' counts as busy; 'interrupted'
# means a walk stopped partway and the folder needs a sync to finish.
INDEXING_NOT_STARTED = "not_started"
INDEXING_IN_PROGRESS = "in_progress"
INDEXING_COMPLETED = "completed"
INDEXING_INTERRUPTED = "interrupted"
INDEXING_STATUSES = (
    INDEXING_NOT_STARTED,
    INDEXING_IN_PROGRESS,
    INDEXING_COMPLETED,
    INDEXING_INTERRUPTED,
)


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DATABASE_PATH)
    # Enforce foreign-key constraints on the connection before any transaction starts.
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def db_create_folders_table() -> None:
    conn = None
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS folders (
                folder_id TEXT PRIMARY KEY,
                parent_folder_id TEXT,
                folder_path TEXT UNIQUE,
                last_modified_time INTEGER,
                AI_Tagging BOOLEAN,
                taggingCompleted BOOLEAN,
                indexing_status TEXT DEFAULT 'not_started',
                FOREIGN KEY (parent_folder_id) REFERENCES folders(folder_id) ON DELETE CASCADE
            )
            """
        )
        conn.commit()
    finally:
        if conn is not None:
            conn.close()


def db_insert_folders_rows(
    cursor: sqlite3.Cursor, folders_data: List[FolderData]
) -> None:
    """Insert folder rows using INSERT OR IGNORE on an existing cursor."""
    if not folders_data:
        return
    cursor.executemany(
        """INSERT OR IGNORE INTO folders (folder_id, folder_path, parent_folder_id, last_modified_time, AI_Tagging, taggingCompleted) VALUES (?, ?, ?, ?, ?, ?)""",
        folders_data,
    )


def db_insert_folders_batch(folders_data: List[FolderData]) -> None:
    """
    Insert multiple folders in a single database transaction.
    folders_data: list of tuples (folder_id, folder_path,
    parent_folder_id,last_modified_time, AI_Tagging, taggingCompleted)
    """
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()

    try:
        db_insert_folders_rows(cursor, folders_data)
        conn.commit()
    except sqlite3.Error as e:
        logger.error(f"Error inserting folders batch: {e}")
        conn.rollback()
        raise e
    finally:
        conn.close()


def db_insert_folder(
    folder_path: FolderPath,
    parent_folder_id: Optional[FolderId] = None,
    AI_Tagging: bool = False,
    taggingCompleted: Optional[bool] = None,
    folder_id: Optional[FolderId] = None,
) -> FolderId:
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()

    try:
        abs_folder_path = os.path.abspath(folder_path)
        if not os.path.isdir(abs_folder_path):
            raise ValueError(f"Error: '{folder_path}' is not a valid directory.")

        cursor.execute(
            "SELECT folder_id FROM folders WHERE folder_path = ?",
            (abs_folder_path,),
        )
        existing_folder = cursor.fetchone()

        if existing_folder:
            return existing_folder[0]

        # Time is in Unix format
        last_modified_time = int(os.path.getmtime(abs_folder_path))

        if folder_id is None:
            folder_id = str(uuid.uuid4())

        cursor.execute(
            "INSERT INTO folders (folder_id, folder_path, parent_folder_id, last_modified_time, AI_Tagging, taggingCompleted) VALUES (?, ?, ?, ?, ?, ?)",
            (
                folder_id,
                abs_folder_path,
                parent_folder_id,
                last_modified_time,
                AI_Tagging,
                taggingCompleted,
            ),
        )

        conn.commit()
        return folder_id
    finally:
        conn.close()


def db_get_folder_id_from_path(folder_path: FolderPath) -> Optional[FolderId]:
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()
    try:
        abs_folder_path = os.path.abspath(folder_path)
        cursor.execute(
            "SELECT folder_id FROM folders WHERE folder_path = ?",
            (abs_folder_path,),
        )
        result = cursor.fetchone()
        return result[0] if result else None
    finally:
        conn.close()


def db_get_folder_path_from_id(folder_id: FolderId) -> Optional[FolderPath]:
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT folder_path FROM folders WHERE folder_id = ?",
            (folder_id,),
        )
        result = cursor.fetchone()
        return result[0] if result else None
    finally:
        conn.close()


def db_get_all_folders() -> List[FolderPath]:
    # try/finally, not `with`: sqlite3's context manager commits the
    # transaction but leaves the connection (and its file handle) open.
    conn = sqlite3.connect(DATABASE_PATH)
    try:
        rows = conn.execute("SELECT folder_path FROM folders").fetchall()
        return [row[0] for row in rows] if rows else []
    finally:
        conn.close()


def db_get_all_folder_ids() -> List[FolderId]:
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT folder_id from folders")
        rows = cursor.fetchall()
        return [row[0] for row in rows] if rows else []
    finally:
        conn.close()


def db_delete_folders_batch(
    folder_ids: List[FolderId], keep_subfolders: bool = False
) -> int:
    """
    Delete multiple folders in a single database transaction.
    folder_ids: list of folder IDs to delete
    keep_subfolders: if True, surviving subfolders are re-attached to the nearest
        surviving ancestor (or become top-level) instead of cascading away.
    Returns the number of folders deleted
    """
    if not folder_ids:
        return 0

    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()

    try:
        # Enable foreign keys for cascading deletes
        cursor.execute("PRAGMA foreign_keys = ON;")
        conn.commit()

        # Create placeholders for the IN clause
        placeholders = ",".join("?" * len(folder_ids))

        if keep_subfolders:
            # Hop children up one level per pass so they skip every deleted
            # ancestor; a chain can't be longer than the ids being deleted.
            for _ in range(len(folder_ids)):
                cursor.execute(
                    f"""
                    UPDATE folders
                    SET parent_folder_id = (
                        SELECT p.parent_folder_id FROM folders p
                        WHERE p.folder_id = folders.parent_folder_id
                    )
                    WHERE parent_folder_id IN ({placeholders})
                      AND folder_id NOT IN ({placeholders})
                    """,
                    folder_ids + folder_ids,
                )
                if cursor.rowcount == 0:
                    break

        cursor.execute(
            f"DELETE FROM folders WHERE folder_id IN ({placeholders})",
            folder_ids,
        )

        deleted_count = cursor.rowcount
        conn.commit()
        return deleted_count
    except sqlite3.Error as e:
        logger.error(f"Error deleting folders batch: {e}")
        conn.rollback()
        raise e
    finally:
        conn.close()


def db_delete_folder(folder_path: FolderPath) -> None:
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()
    try:
        abs_folder_path = os.path.abspath(folder_path)
        cursor.execute(
            "PRAGMA foreign_keys = ON;"
        )  # Important for deleting rows in image_id_mapping and images table because they reference this folder_id
        conn.commit()
        cursor.execute(
            "SELECT folder_id FROM folders WHERE folder_path = ?",
            (abs_folder_path,),
        )
        existing_folder = cursor.fetchone()

        if not existing_folder:
            raise ValueError(
                f"Error: Folder '{folder_path}' does not exist in the database."
            )

        cursor.execute(
            "DELETE FROM folders WHERE folder_path = ?",
            (abs_folder_path,),
        )

        conn.commit()
    finally:
        conn.close()


def db_apply_parent_ids_for_subtree(
    cursor: sqlite3.Cursor, folder_map: FolderMap
) -> None:
    """Set parent_folder_id for mapped rows whose parent_folder_id is still NULL."""
    for folder_path, (_folder_id, parent_id) in folder_map.items():
        if parent_id:
            cursor.execute(
                """
                UPDATE folders
                SET parent_folder_id = ?
                WHERE folder_path = ? AND parent_folder_id IS NULL
                """,
                (parent_id, folder_path),
            )


def db_update_parent_ids_for_subtree(
    root_folder_path: FolderPath, folder_map: FolderMap
) -> None:
    """
    Update parent_folder_id for all folders in the subtree rooted at root_folder_path.
    Only updates folders whose parent_folder_id is NULL.
    folder_map: dict mapping folder_path to tuple of (folder_id, parent_id)
    """
    conn = _connect()
    cursor = conn.cursor()
    try:
        db_apply_parent_ids_for_subtree(cursor, folder_map)
        conn.commit()
    except sqlite3.Error as e:
        logger.error(f"Error updating parent IDs for subtree: {e}")
        conn.rollback()
        raise
    finally:
        conn.close()


def db_insert_folder_tree(
    root_path: FolderPath,
    folders_data: List[FolderData],
    folder_map: FolderMap,
) -> Tuple[FolderId, FolderMap]:
    """Atomically insert folder rows, resolve persisted IDs, and link parents."""
    abs_root = os.path.abspath(root_path)
    conn = _connect()
    cursor = conn.cursor()
    try:
        db_insert_folders_rows(cursor, folders_data)

        # INSERT OR IGNORE keeps existing folder_ids for already-tracked subfolders;
        # resolve persisted IDs on the same connection before updating parent links.
        persisted_ids = db_fetch_folder_ids_by_paths(cursor, list(folder_map.keys()))
        remapped_map: FolderMap = {}
        for folder_path, (generated_id, existing_parent) in folder_map.items():
            actual_id = persisted_ids.get(folder_path, generated_id)
            if folder_path == abs_root:
                actual_parent = existing_parent
            else:
                parent_path = os.path.dirname(folder_path)
                actual_parent = (
                    remapped_map[parent_path][0]
                    if parent_path in remapped_map
                    else existing_parent
                )
            remapped_map[folder_path] = (actual_id, actual_parent)

        db_apply_parent_ids_for_subtree(cursor, remapped_map)
        conn.commit()
        return remapped_map[abs_root][0], remapped_map
    except (sqlite3.Error, KeyError) as e:
        logger.error(f"Error inserting folder tree: {e}")
        conn.rollback()
        raise
    finally:
        conn.close()


def db_folder_exists(folder_path: FolderPath) -> bool:
    """
    Check if a folder exists in the database.
    Returns True if the folder exists, False otherwise.
    """
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()
    try:
        abs_path = os.path.abspath(folder_path)
        cursor.execute(
            "SELECT folder_id FROM folders WHERE folder_path = ?", (abs_path,)
        )
        result = cursor.fetchone()
        return bool(result)
    finally:
        conn.close()


def db_find_parent_folder_id(folder_path: FolderPath) -> Optional[FolderId]:
    """
    Find the folder_id of the parent folder by checking if the parent path exists in the DB.
    Returns the parent folder_id if found, None otherwise.
    """
    parent_path = os.path.dirname(folder_path)
    if not parent_path or parent_path == folder_path:  # Root directory
        return None

    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT folder_id FROM folders WHERE folder_path = ?", (parent_path,)
        )
        result = cursor.fetchone()
        return result[0] if result else None
    finally:
        conn.close()


def db_update_ai_tagging_batch(
    folder_ids: List[FolderId], ai_tagging_enabled: bool
) -> int:
    """
    Update AI_Tagging status for multiple folders in a single transaction.
    folder_ids: list of folder IDs to update
    ai_tagging_enabled: boolean value to set for AI_Tagging
    Returns the number of folders updated
    """
    if not folder_ids:
        return 0

    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()

    try:
        # Create placeholders for the IN clause
        placeholders = ",".join("?" * len(folder_ids))

        cursor.execute(
            f"UPDATE folders SET AI_Tagging = ? WHERE folder_id IN ({placeholders})",
            [ai_tagging_enabled, *folder_ids],
        )

        updated_count = cursor.rowcount
        conn.commit()
        return updated_count
    except sqlite3.Error as e:
        logger.error(f"Error updating AI tagging batch: {e}")
        conn.rollback()
        raise e
    finally:
        conn.close()


def db_enable_ai_tagging_batch(folder_ids: List[FolderId]) -> int:
    """
    Enable AI tagging for multiple folders.
    folder_ids: list of folder IDs to enable AI tagging for
    Returns the number of folders updated
    """
    return db_update_ai_tagging_batch(folder_ids, True)


def db_disable_ai_tagging_batch(folder_ids: List[FolderId]) -> int:
    """
    Disable AI tagging for multiple folders.
    folder_ids: list of folder IDs to disable AI tagging for
    Returns the number of folders updated
    """
    return db_update_ai_tagging_batch(folder_ids, False)


def db_path_prefix_bounds(root_path: str) -> Tuple[str, str, str]:
    """Return exact root path plus separator-bounded child prefixes."""
    is_drive_path = (
        len(root_path) >= 2
        and root_path[0].isalpha()
        and root_path[1] == ":"
        and (len(root_path) == 2 or root_path[2] in ("/", "\\"))
    )
    is_windows = os.name == "nt" or is_drive_path
    if not (root_path.startswith("/") or is_drive_path):
        root_path = os.path.abspath(root_path)

    if is_windows:
        normalized = root_path.rstrip("/\\")
        if not normalized:
            root_only = root_path[:1] or os.sep
            return root_only, root_only, root_only
        if (
            len(normalized) == 2
            and normalized[1] == ":"
            and root_path.endswith(("/", "\\"))
        ):
            return root_path, normalized + "/", normalized + "\\"
        return normalized, normalized + "/", normalized + "\\"

    # On POSIX, backslash is a literal filename character, so strip only '/'.
    normalized = root_path.rstrip("/")
    if not normalized:
        return "/", "/", "/"
    posix_prefix = normalized + "/"
    return normalized, posix_prefix, posix_prefix


def db_get_folder_ids_by_path_prefix(root_path: str) -> List[FolderIdPath]:
    """Get all folder IDs and paths equal to or nested beneath root_path."""
    exact_root, posix_prefix, win_prefix = db_path_prefix_bounds(root_path)
    conn = _connect()
    cursor = conn.cursor()

    try:
        # Compare with exact separator bounds rather than LIKE so siblings
        # (/photos vs /photos2) and '%'/'_' characters never match unrelated trees.
        cursor.execute(
            """
            SELECT folder_id, folder_path FROM folders
            WHERE folder_path = ?
               OR substr(folder_path, 1, ?) = ?
               OR substr(folder_path, 1, ?) = ?
        """,
            (
                exact_root,
                len(posix_prefix),
                posix_prefix,
                len(win_prefix),
                win_prefix,
            ),
        )

        return cursor.fetchall()
    finally:
        conn.close()


def db_fetch_folder_ids_by_paths(
    cursor: sqlite3.Cursor, folder_paths: List[FolderPath]
) -> Dict[FolderPath, FolderId]:
    """Fetch folder_path -> folder_id mappings in chunks bounded by SQLITE_ID_CHUNK."""
    if not folder_paths:
        return {}

    abs_paths = list(dict.fromkeys(os.path.abspath(path) for path in folder_paths))
    path_to_id: Dict[FolderPath, FolderId] = {}
    for start in range(0, len(abs_paths), SQLITE_ID_CHUNK):
        chunk = abs_paths[start : start + SQLITE_ID_CHUNK]
        placeholders = ",".join("?" * len(chunk))
        cursor.execute(
            f"SELECT folder_path, folder_id FROM folders WHERE folder_path IN ({placeholders})",
            chunk,
        )
        path_to_id.update(dict(cursor.fetchall()))
    return path_to_id


def db_get_folder_ids_by_paths(
    folder_paths: List[FolderPath],
) -> Dict[FolderPath, FolderId]:
    """
    Get folder IDs for multiple folder paths in chunked database queries.

    Args:
        folder_paths: List of folder paths to look up

    Returns:
        Dictionary mapping folder paths to their corresponding folder IDs
    """
    if not folder_paths:
        return {}

    conn = _connect()
    cursor = conn.cursor()

    try:
        return db_fetch_folder_ids_by_paths(cursor, folder_paths)
    finally:
        conn.close()


def db_get_all_folder_details() -> (
    List[Tuple[str, str, Optional[str], int, bool, Optional[bool], str, int, int]]
):
    """
    Get all folder details including folder_id, folder_path, parent_folder_id,
    last_modified_time, AI_Tagging, taggingCompleted, indexing_status,
    image_count and video_count.
    Returns list of tuples with all folder information.
    """
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()

    try:
        # Count each media table in its own pre-aggregated subquery instead of
        # joining both onto folders at once. Joining both multiplies the rows
        # (a folder with 3 images and 4 videos yields 12 join rows), so the old
        # COUNT(DISTINCT ...) query scanned images x videos rows per folder.
        cursor.execute(
            """
            SELECT
                f.folder_id,
                f.folder_path,
                f.parent_folder_id,
                f.last_modified_time,
                f.AI_Tagging,
                f.taggingCompleted,
                f.indexing_status,
                COALESCE(i.image_count, 0) as image_count,
                COALESCE(v.video_count, 0) as video_count
            FROM folders f
            LEFT JOIN (
                SELECT folder_id, COUNT(id) as image_count
                FROM images GROUP BY folder_id
            ) i ON i.folder_id = f.folder_id
            LEFT JOIN (
                SELECT folder_id, COUNT(id) as video_count
                FROM videos GROUP BY folder_id
            ) v ON v.folder_id = f.folder_id
            ORDER BY f.folder_path
            """
        )
        return cursor.fetchall()
    finally:
        conn.close()


def db_get_direct_child_folders(parent_folder_id: str) -> List[Tuple[str, str]]:
    """
    Get all direct child folders (not subfolders) for a given parent folder.
    Returns list of tuples (folder_id, folder_path).
    """
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()

    try:
        cursor.execute(
            """
            SELECT folder_id, folder_path FROM folders 
            WHERE parent_folder_id = ?
        """,
            (parent_folder_id,),
        )

        return cursor.fetchall()
    finally:
        conn.close()


def db_set_tagging_completed(completed: bool) -> int:
    """
    Mark every AI-tagged folder as finished tagging, or back to pending.

    The column exists on the folders table but nothing used to write it after
    insert, so anything reading it saw every AI-tagged folder as permanently
    mid-tagging. The tagging sequences now clear it on entry and set it on
    exit. Returns the number of folders updated.
    """
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE folders SET taggingCompleted = ? WHERE AI_Tagging = 1",
            (1 if completed else 0,),
        )
        conn.commit()
        return cursor.rowcount
    except sqlite3.Error as e:
        logger.error(f"Error updating tagging completion: {e}")
        conn.rollback()
        return 0
    finally:
        conn.close()


def db_clear_stale_processing_flags() -> int:
    """
    Clear processing flags left behind by a previous session.

    Call only at startup. Indexing and tagging both run in the executor and
    are only ever started by a request, so nothing can be in flight yet: any
    folder still marked busy was interrupted, or predates the code that
    finishes the flag. Either way it would block memory generation forever.

    An interrupted walk becomes 'interrupted', not 'completed': it stopped
    partway, so the folder's images are incomplete and it still needs a sync.
    Not 'not_started' either, which reads as queued and would leave the UI
    waiting on a walk nobody is going to run.

    Returns the number of folders corrected.
    """
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()
    try:
        # One statement, not two: a folder that is both mid-tagging and
        # mid-index is one folder, and counting each flag would report two.
        cursor.execute(
            """
            UPDATE folders
               SET taggingCompleted = CASE
                       WHEN AI_Tagging = 1 AND IFNULL(taggingCompleted, 0) = 0
                       THEN 1
                       ELSE taggingCompleted
                   END,
                   indexing_status = CASE
                       WHEN indexing_status = ? THEN ?
                       ELSE indexing_status
                   END
             WHERE (AI_Tagging = 1 AND IFNULL(taggingCompleted, 0) = 0)
                OR indexing_status = ?
            """,
            (INDEXING_IN_PROGRESS, INDEXING_INTERRUPTED, INDEXING_IN_PROGRESS),
        )
        corrected = cursor.rowcount
        conn.commit()
        if corrected:
            logger.info(f"Cleared stale processing flags on {corrected} folder(s)")
        return corrected
    except sqlite3.Error as e:
        logger.error(f"Error clearing stale processing flags: {e}")
        conn.rollback()
        return 0
    finally:
        conn.close()


def db_update_folder_indexing_status(folder_id: str, status: str) -> None:
    """
    Update the indexing_status of a specific folder.

    The column has no CHECK constraint, so a typo would otherwise persist as a
    status nothing recognises and the folder would read as busy forever.
    """
    if status not in INDEXING_STATUSES:
        raise ValueError(f"unknown indexing status: {status}")

    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()
    try:
        cursor.execute(
            "UPDATE folders SET indexing_status = ? WHERE folder_id = ?",
            (status, folder_id),
        )
        conn.commit()
    except sqlite3.Error as e:
        logger.error(f"Error updating indexing status: {e}")
        conn.rollback()
    finally:
        conn.close()
