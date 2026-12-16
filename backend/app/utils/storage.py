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
from app.utils.videos import video_util_purge_frame_cache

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


def _purge_thumbnails() -> int:
    """Delete the thumbnail cache and return the bytes reclaimed. Thumbnails
    regenerate on view, so this is safe -- no DB record or original is touched."""
    reclaimed, _ = _sum_folder_size(THUMBNAIL_IMAGES_PATH)
    if os.path.isdir(THUMBNAIL_IMAGES_PATH):
        try:
            shutil.rmtree(THUMBNAIL_IMAGES_PATH)
        except OSError as e:
            logger.error(f"Error purging thumbnail cache: {e}")
            return 0
    logger.info(f"Purged thumbnail cache, reclaimed {reclaimed} bytes")
    return reclaimed


def storage_util_clear_cache() -> int:
    """Clear the regenerable caches (thumbnails + video frames) and return the
    total bytes reclaimed. Reuses the existing frame-cache purge so AI tags,
    face clusters, and database records are left intact."""
    reclaimed = _purge_thumbnails()
    reclaimed += video_util_purge_frame_cache()
    return reclaimed
