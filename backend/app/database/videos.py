# Standard library imports
import os
import sqlite3
from typing import Any, List, Mapping, Optional, Tuple, TypedDict, Union
import json

from datetime import datetime

# App-specific imports
from app.config.settings import (
    DATABASE_PATH,
)
from app.logging.setup_logging import get_logger

# Initialize logger
logger = get_logger(__name__)

# Type definitions
VideoId = str
VideoPath = str
FolderId = str


class VideoRecord(TypedDict, total=False):
    """Represents the full videos table structure"""

    id: VideoId
    path: VideoPath
    folder_id: FolderId
    thumbnailPath: Optional[str]
    metadata: Union[Mapping[str, Any], str]
    isTagged: bool
    facesScanned: bool
    isFavourite: bool
    captured_at: Optional[datetime]
    favouritedAt: Optional[datetime]


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DATABASE_PATH)
    # Ensure ON DELETE CASCADE and other FKs are enforced
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def db_create_videos_table() -> None:
    conn = _connect()
    cursor = conn.cursor()

    # isTagged tracks the keyframe sampling pass (see video_frames). thumbnailPath
    # is nullable: a codec OpenCV cannot decode is still indexed, with a placeholder.
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS videos (
            id TEXT PRIMARY KEY,
            path VARCHAR UNIQUE,
            folder_id INTEGER,
            thumbnailPath TEXT UNIQUE,
            metadata TEXT,
            isTagged BOOLEAN DEFAULT 0,
            facesScanned BOOLEAN DEFAULT 0,
            isFavourite BOOLEAN DEFAULT 0,
            captured_at DATETIME,
            favouritedAt DATETIME,
            FOREIGN KEY (folder_id) REFERENCES folders(folder_id) ON DELETE CASCADE
        )
    """
    )

    cursor.execute(
        "CREATE INDEX IF NOT EXISTS ix_videos_captured_at ON videos(captured_at)"
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS excluded_video_paths (
            path TEXT PRIMARY KEY,
            folder_id TEXT,
            FOREIGN KEY (folder_id) REFERENCES folders(folder_id) ON DELETE CASCADE
        )
        """
    )

    # Guarded ALTERs because shipped databases predate these columns and
    # CREATE IF NOT EXISTS won't add them.
    cursor.execute("PRAGMA table_info(videos)")
    columns = {row[1] for row in cursor.fetchall()}

    # favouritedAt: when the video was last favourited (NULL if never, or
    # pre-dates this column).
    if "favouritedAt" not in columns:
        cursor.execute("ALTER TABLE videos ADD COLUMN favouritedAt DATETIME")

    # facesScanned: whether face detection has run over this video's keyframes.
    # Separate from isTagged because finding people is opt-in and arrived
    # later, so a tagged video can still be waiting for a face scan.
    if "facesScanned" not in columns:
        cursor.execute("ALTER TABLE videos ADD COLUMN facesScanned BOOLEAN DEFAULT 0")

    conn.commit()
    conn.close()


def db_bulk_insert_videos(
    video_records: List[VideoRecord], *, verify_sources: bool = False
) -> bool:
    """Insert multiple video records in a single transaction."""
    return db_upsert_videos(video_records, verify_sources=verify_sources) is not None


def db_upsert_videos(
    video_records: List[VideoRecord], *, verify_sources: bool = False
) -> Optional[set[str]]:
    """Return thumbnail paths no longer referenced after commit, or None on failure."""
    if not video_records:
        return set()

    conn = _connect()
    cursor = conn.cursor()

    try:
        # Source verification and thumbnail ownership must use the same write
        # lock as the upsert so concurrent scans and deletions can't change them.
        cursor.execute("BEGIN IMMEDIATE")
        unused_thumbnails = {
            thumbnail
            for record in video_records
            if (thumbnail := record.get("thumbnailPath"))
        }
        if verify_sources:
            video_records = [
                record for record in video_records if os.path.isfile(record["path"])
            ]

        paths = list(
            {record["path"] for record in video_records if record.get("thumbnailPath")}
        )
        chunk_size = 500
        for i in range(0, len(paths), chunk_size):
            chunk = paths[i : i + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            cursor.execute(
                f"""SELECT thumbnailPath FROM videos
                WHERE path IN ({placeholders}) AND thumbnailPath IS NOT NULL""",
                chunk,
            )
            unused_thumbnails.update(thumbnail for (thumbnail,) in cursor)

        cursor.executemany(
            """
            INSERT INTO videos (id, path, folder_id, thumbnailPath, metadata, isTagged, captured_at)
            SELECT :id, :path, :folder_id, :thumbnailPath, :metadata, :isTagged, :captured_at
            WHERE NOT EXISTS (
                -- A scan may have started before the user removed the video.
                SELECT 1 FROM excluded_video_paths WHERE path = :path_norm
            )
            ON CONFLICT(path) DO UPDATE SET
                folder_id=excluded.folder_id,
                thumbnailPath=COALESCE(excluded.thumbnailPath, videos.thumbnailPath),
                metadata=excluded.metadata,
                isTagged=CASE
                    WHEN excluded.isTagged THEN 1
                    ELSE videos.isTagged
                END,
                -- Not COALESCE: every record comes from a full re-read of
                -- the file, so NULL means "no capture date exists" and has to
                -- overwrite a bad one a previous extractor guessed.
                captured_at=excluded.captured_at
            """,
            [
                {
                    **record,
                    "path_norm": os.path.normcase(os.path.abspath(record["path"])),
                }
                for record in video_records
            ],
        )

        # Keep posters still referenced by a row, including rows skipped by
        # exclusions and rows that kept their old poster via COALESCE.
        candidates = list(unused_thumbnails)
        for i in range(0, len(candidates), chunk_size):
            chunk = candidates[i : i + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            cursor.execute(
                f"SELECT thumbnailPath FROM videos WHERE thumbnailPath IN ({placeholders})",
                chunk,
            )
            unused_thumbnails.difference_update(thumbnail for (thumbnail,) in cursor)

        conn.commit()
        return unused_thumbnails
    except sqlite3.Error as e:
        logger.error(f"Error inserting video records: {e}")
        conn.rollback()
        return None
    finally:
        conn.close()


def db_get_all_videos() -> List[dict]:
    """
    Get all videos from the database.

    Returns:
        List of dictionaries containing all video data
    """
    conn = _connect()
    cursor = conn.cursor()

    try:
        cursor.execute(
            """
            SELECT id, path, folder_id, thumbnailPath, metadata, isTagged, isFavourite, captured_at, favouritedAt
            FROM videos
            ORDER BY path
            """
        )

        results = cursor.fetchall()

        return _build_video_dicts(results)

    except sqlite3.Error as e:
        logger.error(f"Error getting all videos: {e}")
        return []
    finally:
        conn.close()


def _build_video_dicts(rows: List[Tuple]) -> List[dict]:
    """Turn the shared 8-column video SELECT into dicts, attaching each
    video's display tags."""
    from app.database.video_frames import db_get_video_tags
    from app.utils.images import image_util_parse_metadata

    tags_by_video = db_get_video_tags([row[0] for row in rows])

    videos = []
    for (
        video_id,
        path,
        folder_id,
        thumbnail_path,
        metadata,
        is_tagged,
        is_favourite,
        captured_at,
        favourited_at,
    ) in rows:
        videos.append(
            {
                "id": video_id,
                "path": path,
                "folder_id": str(folder_id),
                "thumbnailPath": thumbnail_path,
                "metadata": image_util_parse_metadata(metadata),
                "isTagged": bool(is_tagged),
                "isFavourite": bool(is_favourite),
                "captured_at": captured_at if captured_at else None,
                "favouritedAt": favourited_at if favourited_at else None,
                "tags": tags_by_video.get(video_id) or None,
            }
        )

    return videos


def db_get_video_index_by_folder_ids(
    folder_ids: List[FolderId],
) -> List[Tuple[VideoPath, Optional[str], Optional[str]]]:
    """
    Get what is already indexed for the given folders, so a rescan can tell
    unchanged files from replaced ones.

    Args:
        folder_ids: List of folder IDs to look up

    Returns:
        List of tuples containing (path, thumbnail_path, metadata_json)
    """
    if not folder_ids:
        return []

    conn = _connect()
    cursor = conn.cursor()

    try:
        placeholders = ",".join("?" for _ in folder_ids)
        cursor.execute(
            f"""
            SELECT path, thumbnailPath, metadata
            FROM videos
            WHERE folder_id IN ({placeholders})
            """,
            folder_ids,
        )
        return cursor.fetchall()
    except sqlite3.Error as e:
        logger.error(f"Error getting video index by folder IDs: {e}")
        return []
    finally:
        conn.close()


def db_get_videos_by_ids(video_ids: List[VideoId]) -> List[dict]:
    """Get videos by ID, preserving the order of video_ids."""
    if not video_ids:
        return []

    conn = _connect()
    cursor = conn.cursor()

    try:
        rows = []
        # Chunked by 500 to stay under SQLite's 999-variable limit.
        chunk_size = 500
        for i in range(0, len(video_ids), chunk_size):
            chunk = video_ids[i : i + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            cursor.execute(
                f"""
                SELECT id, path, folder_id, thumbnailPath, metadata, isTagged,
                       isFavourite, captured_at, favouritedAt
                FROM videos
                WHERE id IN ({placeholders})
                """,
                chunk,
            )
            rows.extend(cursor.fetchall())

        video_lookup = {video["id"]: video for video in _build_video_dicts(rows)}
        return [
            video_lookup[video_id] for video_id in video_ids if video_id in video_lookup
        ]

    except sqlite3.Error as e:
        logger.error(f"Error getting videos by IDs: {e}")
        raise
    finally:
        conn.close()


def db_get_videos_by_folder_ids(
    folder_ids: List[FolderId],
) -> List[Tuple[VideoId, VideoPath, Optional[str]]]:
    """
    Get all videos that belong to the specified folder IDs.

    Args:
        folder_ids: List of folder IDs to search for videos

    Returns:
        List of tuples containing (video_id, video_path, thumbnail_path)
    """
    if not folder_ids:
        return []

    conn = _connect()
    cursor = conn.cursor()

    try:
        placeholders = ",".join("?" for _ in folder_ids)
        cursor.execute(
            f"""
            SELECT id, path, thumbnailPath
            FROM videos
            WHERE folder_id IN ({placeholders})
            """,
            folder_ids,
        )
        return cursor.fetchall()
    except sqlite3.Error as e:
        logger.error(f"Error getting videos by folder IDs: {e}")
        return []
    finally:
        conn.close()


def db_delete_videos_by_ids(video_ids: List[VideoId]) -> bool:
    """Delete videos from the database by ID."""
    return db_delete_videos(video_ids) is not None


def db_delete_videos(
    video_ids: List[VideoId], *, exclude_paths: bool = False
) -> Optional[dict[VideoId, Optional[str]]]:
    """Return the deleted IDs and their thumbnail paths, or None on failure."""
    if not video_ids:
        return {}

    conn = _connect()
    cursor = conn.cursor()

    try:
        # Exclusions and row deletion must commit together so an in-flight
        # scan cannot re-add a file the user kept on their device.
        cursor.execute("BEGIN IMMEDIATE")
        deleted: dict[VideoId, Optional[str]] = {}
        chunk_size = 500
        for i in range(0, len(video_ids), chunk_size):
            chunk = video_ids[i : i + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            cursor.execute(
                f"""
                SELECT id, path, folder_id, thumbnailPath
                FROM videos WHERE id IN ({placeholders})
                """,
                chunk,
            )
            rows = cursor.fetchall()
            if exclude_paths:
                cursor.executemany(
                    "INSERT OR IGNORE INTO excluded_video_paths (path, folder_id) VALUES (?, ?)",
                    [
                        (os.path.normcase(os.path.abspath(path)), folder_id)
                        for _, path, folder_id, _ in rows
                    ],
                )
            cursor.execute(f"DELETE FROM videos WHERE id IN ({placeholders})", chunk)
            if cursor.rowcount != len(rows):
                raise sqlite3.IntegrityError("Some video rows could not be deleted")
            deleted.update((video_id, thumbnail) for video_id, _, _, thumbnail in rows)

        conn.commit()
        logger.info(f"Deleted {len(deleted)} video(s) from database")
        return {
            video_id: deleted[video_id] for video_id in video_ids if video_id in deleted
        }
    except sqlite3.Error as e:
        logger.error(f"Error deleting videos: {e}")
        conn.rollback()
        return None
    finally:
        conn.close()


def db_get_excluded_video_paths() -> set[VideoPath]:
    """Return normalized paths that should be skipped by folder scans."""
    conn = _connect()
    try:
        rows = conn.execute("SELECT path FROM excluded_video_paths")
        return {path for (path,) in rows}
    except sqlite3.Error as e:
        logger.error(f"Error getting excluded video paths: {e}")
        return set()
    finally:
        conn.close()


def db_toggle_video_favourite_status(video_id: str) -> bool:
    conn = _connect()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT id FROM videos WHERE id = ?", (video_id,))
        if not cursor.fetchone():
            return False
        cursor.execute(
            """
            UPDATE videos
            SET favouritedAt = CASE
                    WHEN isFavourite = 1 THEN favouritedAt
                    ELSE CURRENT_TIMESTAMP
                END,
                isFavourite = CASE WHEN isFavourite = 1 THEN 0 ELSE 1 END
            WHERE id = ?
            """,
            (video_id,),
        )
        conn.commit()
        return cursor.rowcount > 0
    except sqlite3.Error as e:
        logger.error(f"Database error: {e}")
        conn.rollback()
        return False
    finally:
        conn.close()


def db_get_video_by_id(video_id: str) -> Optional[dict]:
    """
    Get a single video by ID with its favorite status.
    """
    conn = _connect()
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            SELECT id, path, folder_id, thumbnailPath, metadata, isTagged, isFavourite
            FROM videos
            WHERE id = ?
        """,
            (video_id,),
        )
        row = cursor.fetchone()
        if not row:
            return None
        try:
            metadata = json.loads(row[4]) if row[4] else {}
        except json.JSONDecodeError:
            metadata = {}
        return {
            "id": row[0],
            "path": row[1],
            "folder_id": str(row[2]),
            "thumbnailPath": row[3],
            "metadata": metadata,
            "isTagged": bool(row[5]),
            "isFavourite": bool(row[6]),
        }
    finally:
        conn.close()
