from __future__ import annotations

import os
import shutil
import sqlite3
from typing import Dict, List, Tuple, TypedDict

from app.config.settings import (
    DATABASE_PATH,
    MODEL_EXPORTS_PATH,
    THUMBNAIL_IMAGES_PATH,
    VIDEO_FRAMES_PATH,
)
from app.database.images import db_get_all_images
from app.database.videos import db_get_all_videos
from app.logging.setup_logging import get_logger
from app.utils.videos import video_util_purge_frame_cache

logger = get_logger(__name__)


class CacheClearRejected(Exception):
    """Raised when clearing the cache would delete indexed originals.

    Signals that a purge was refused -- not that one failed partway. The route
    turns this into a 409 so the user keeps their originals intact."""


class CacheClearFailed(Exception):
    """Raised when the purge cannot proceed safely or did not complete.

    Used when the originals lookup fails (so we cannot prove the cache holds no
    originals) or when a purge step leaves files behind. The route turns this
    into a 500; nothing is reported as a false success."""


class MediaSize(TypedDict):
    bytes: int
    count: int


def _sum_folder_size(path: str) -> Tuple[int, int]:
    """Walk a folder, returning (total bytes, file count). Missing folder -> 0, 0."""
    total = 0
    count = 0
    if not path or not os.path.isdir(path):
        return 0, 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
                count += 1
            except OSError:
                # File vanished between walk and stat; skip it rather than fail.
                continue
    return total, count


def _sum_indexed_media(records: List[dict]) -> MediaSize:
    """Sum on-disk sizes of indexed media from their DB paths. Reads file
    metadata only -- never opens, moves, or alters the user's originals."""
    total = 0
    count = 0
    for record in records:
        file_path = record.get("path")
        if not file_path:
            continue
        try:
            total += os.path.getsize(file_path)
            count += 1
        except OSError:
            continue
    return {"bytes": total, "count": count}


def storage_util_get_stats() -> Dict:
    """Aggregate PictoPy's storage footprint.

    Library figures (photos vs videos) come from the indexed DB records and are
    read-only. Cache figures cover the regenerable thumbnail and video-frame
    folders. Database and model sizes are reported read-only for context.
    """
    photos = _sum_indexed_media(db_get_all_images())
    videos = _sum_indexed_media(db_get_all_videos())

    thumb_bytes, thumb_count = _sum_folder_size(THUMBNAIL_IMAGES_PATH)
    frame_bytes, frame_count = _sum_folder_size(VIDEO_FRAMES_PATH)

    database_bytes = (
        os.path.getsize(DATABASE_PATH) if os.path.exists(DATABASE_PATH) else 0
    )
    models_bytes, _ = _sum_folder_size(MODEL_EXPORTS_PATH)

    return {
        "library": {"photos": photos, "videos": videos},
        "cache": {
            "thumbnails": {"bytes": thumb_bytes, "count": thumb_count},
            "video_frames": {"bytes": frame_bytes, "count": frame_count},
            "total_bytes": thumb_bytes + frame_bytes,
        },
        "database_bytes": database_bytes,
        "models_bytes": models_bytes,
    }


def _resolve(path: str) -> str:
    """Canonical absolute path with symlinks resolved, trailing separator kept
    off, so containment checks compare real on-disk locations."""
    return os.path.realpath(os.path.abspath(path))


def _is_within(child: str, parent: str) -> bool:
    """True if `child` is `parent` or sits anywhere beneath it, after both have
    been resolved to real paths. Guards the rmtree against deleting originals
    that live inside -- or are symlinked under -- the cache folder."""
    parent_r = _resolve(parent)
    child_r = _resolve(child)
    if child_r == parent_r:
        return True
    return child_r.startswith(parent_r + os.sep)


def _indexed_original_paths() -> List[str]:
    """Resolved on-disk paths of every indexed photo and video original.

    Queries the database directly so a failed lookup RAISES (sqlite3.Error)
    rather than being swallowed into an empty list. The guard relies on this:
    an empty result must mean "no originals", never "the query failed"."""
    paths: List[str] = []
    conn = sqlite3.connect(DATABASE_PATH)
    try:
        cursor = conn.cursor()
        for table in ("images", "videos"):
            cursor.execute(f"SELECT path FROM {table}")  # noqa: S608 (fixed names)
            for (file_path,) in cursor.fetchall():
                if file_path:
                    paths.append(_resolve(file_path))
    finally:
        conn.close()
    return paths


def _guard_caches_have_no_originals(cache_paths: List[str]) -> None:
    """Refuse the clear if any indexed original resolves to inside ANY of the
    cache folders we are about to purge. A folder indexed at e.g.
    PictoPy/thumbnails/vacation OR PictoPy/video_frames/vacation would
    otherwise have its real files deleted by the recursive purge.

    The lookup runs once, up front, so the clear is rejected BEFORE any purge
    begins -- never after one cache has already been deleted. If the originals
    lookup itself fails, raise CacheClearFailed: we cannot prove the caches are
    safe to delete, so we must not delete them."""
    roots = [p for p in cache_paths if p and os.path.isdir(p)]
    if not roots:
        return
    try:
        originals = _indexed_original_paths()
    except sqlite3.Error as e:
        logger.error(f"Could not enumerate indexed originals before clear: {e}")
        raise CacheClearFailed(
            "Could not verify the cache is safe to clear (database lookup "
            "failed). No files were deleted; please try again."
        )
    for original in originals:
        for root in roots:
            if _is_within(original, root):
                raise CacheClearRejected(
                    "A cache folder contains indexed originals; refusing to "
                    "clear so your photos are not deleted. Move the indexed "
                    f"folder out of {root} and try again."
                )


def _purge_thumbnails() -> Tuple[int, bool]:
    """Delete the thumbnail cache. Returns (bytes reclaimed, ok). ok is False if
    deletion failed, so the caller can report the failure instead of pretending
    the cache is gone. Callers must run _guard_caches_have_no_originals first;
    this function performs no guard of its own."""
    reclaimed, _ = _sum_folder_size(THUMBNAIL_IMAGES_PATH)
    if os.path.isdir(THUMBNAIL_IMAGES_PATH):
        try:
            shutil.rmtree(THUMBNAIL_IMAGES_PATH)
        except OSError as e:
            logger.error(f"Error purging thumbnail cache: {e}")
            return 0, False
    logger.info(f"Purged thumbnail cache, reclaimed {reclaimed} bytes")
    return reclaimed, True


def storage_util_clear_cache() -> Tuple[int, bool]:
    """Clear the regenerable caches (thumbnails + video frames). Returns
    (total bytes reclaimed, ok).

    The space stays freed; PictoPy rebuilds a thumbnail the next time it
    processes that file (e.g. on the next folder sync). Until then the gallery
    falls back to the original image, so nothing is broken -- only the cache is
    removed. AI tags, face clusters, and database records are left intact.

    ok is False if EITHER the thumbnail purge or the frame purge leaves files
    behind, so the route can report the failure honestly instead of a false
    success. Raises CacheClearRejected (before deleting anything) if an indexed
    original lives inside the cache folder, or CacheClearFailed if the originals
    lookup could not be completed."""
    # Check BOTH cache roots before deleting anything from either.
    _guard_caches_have_no_originals([THUMBNAIL_IMAGES_PATH, VIDEO_FRAMES_PATH])

    thumb_reclaimed, thumb_ok = _purge_thumbnails()

    frame_reclaimed = video_util_purge_frame_cache()
    # video_util_purge_frame_cache returns 0 on rmtree failure but keeps its own
    # contract (other callers rely on it), so confirm completion here instead:
    # if the frame directory still exists, some frames were not removed.
    frame_ok = not os.path.isdir(VIDEO_FRAMES_PATH)

    return thumb_reclaimed + frame_reclaimed, thumb_ok and frame_ok
