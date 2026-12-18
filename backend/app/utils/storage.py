from __future__ import annotations

import os
import shutil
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
from app.utils.images import image_util_generate_thumbnail
from app.utils.videos import video_util_generate_thumbnail, video_util_purge_frame_cache

logger = get_logger(__name__)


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


def _purge_thumbnails() -> Tuple[int, bool]:
    """Delete the thumbnail cache. Returns (bytes reclaimed, ok). ok is False if
    deletion failed, so the caller can report the failure instead of pretending
    the cache is gone."""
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
    (total bytes reclaimed, ok). Reuses the existing frame-cache purge so AI
    tags, face clusters, and database records are left intact. ok is False if
    any purge step failed, so the route can report partial success honestly."""
    thumb_reclaimed, thumb_ok = _purge_thumbnails()
    frame_reclaimed = video_util_purge_frame_cache()
    return thumb_reclaimed + frame_reclaimed, thumb_ok


def storage_util_regenerate_thumbnails() -> Tuple[int, int]:
    """Rebuild thumbnails for every indexed image and video, reusing the same
    per-item generators the folder scan uses. Returns (regenerated, failed).

    Run after clearing the cache so galleries show thumbnails again instead of
    falling back to full-resolution originals. Each record carries both the
    source path and its target thumbnailPath, so no rescan is needed. Missing
    or unreadable sources are skipped and counted, never fatal.
    """
    os.makedirs(THUMBNAIL_IMAGES_PATH, exist_ok=True)

    regenerated = 0
    failed = 0

    def _regen(records: List[dict], generate) -> None:
        nonlocal regenerated, failed
        for record in records:
            source = record.get("path")
            thumb = record.get("thumbnailPath")
            if not source or not thumb or not os.path.exists(source):
                continue
            try:
                if generate(source, thumb):
                    regenerated += 1
                else:
                    failed += 1
            except Exception as e:  # noqa: BLE001 - never let one file abort the run
                logger.error(f"Error regenerating thumbnail for {source}: {e}")
                failed += 1

    _regen(db_get_all_images(), image_util_generate_thumbnail)
    _regen(db_get_all_videos(), video_util_generate_thumbnail)

    logger.info(
        f"Regenerated {regenerated} thumbnails after cache clear " f"({failed} failed)"
    )
    return regenerated, failed
