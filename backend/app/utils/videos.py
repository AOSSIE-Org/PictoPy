from __future__ import annotations

import os
import shutil
import sqlite3
import uuid
import datetime
import json
import mimetypes
from typing import (
    TYPE_CHECKING,
    Any,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Tuple,
    TypedDict,
)
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from pydantic import ValidationError

from app.config.settings import THUMBNAIL_IMAGES_PATH, VIDEO_FRAMES_PATH
from app.database.videos import (
    VideoRecord,
    db_bulk_upsert_videos,
    db_delete_videos,
    db_get_excluded_video_paths,
    db_get_video_index_by_folder_ids,
    db_get_videos_by_folder_ids,
    db_get_videos_by_ids,
)
from app.utils.extract_location_metadata import (
    DATE_SOURCE_CONTAINER,
    DATE_SOURCE_FILESYSTEM,
    DATE_SOURCE_SIDECAR,
    DATE_SOURCE_UNKNOWN,
    TRUSTED_DATE_SOURCES,
)
from app.schemas.videos import VideoData
from app.utils.takeout_sidecar import takeout_sidecar_read
from app.utils.video_capture_date import video_capture_date_candidates
from app.utils.images import (
    image_util_find_folder_id_for_image,
    image_util_parse_metadata,
    image_util_remove_files,
)
from app.logging.setup_logging import get_logger

if TYPE_CHECKING:
    from app.models.FaceDetector import FaceDetector

logger = get_logger(__name__)


def video_util_to_video_data(videos: List[dict]) -> List[VideoData]:
    """Build per row: one record with unusable metadata shouldn't 500 the
    whole listing and hide every other video."""
    video_data = []
    for video in videos:
        try:
            video_data.append(
                VideoData(
                    id=video["id"],
                    path=video["path"],
                    folder_id=video["folder_id"],
                    thumbnailPath=video["thumbnailPath"],
                    metadata=video["metadata"],
                    isFavourite=video.get("isFavourite", False),
                    favouritedAt=video.get("favouritedAt"),
                    tags=video["tags"],
                )
            )
        except ValidationError as e:
            logger.warning(
                f"Skipping video {video.get('id')} with invalid metadata: {e}"
            )
    return video_data


# Formats WebView2's HTML5 <video> can play; extend deliberately —
# indexing formats the player can't decode gives a broken playback UX.
VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm", ".m4v"}

# path -> (stored thumbnail path, stored metadata) for videos already in the DB
IndexedVideos = Dict[str, Tuple[Optional[str], Mapping[str, Any]]]


def video_util_process_folder_videos(folder_data: List[Tuple[str, str, bool]]) -> bool:
    """Main function to process videos in multiple folders based on provided folder data.

    Args:
        folder_data: List of tuples containing (folder_path, folder_id, recursive)

    Returns:
        bool: True if all folders processed successfully, False otherwise
    """
    try:
        # Ensure thumbnail directory exists
        os.makedirs(THUMBNAIL_IMAGES_PATH, exist_ok=True)

        all_video_records: List[VideoRecord] = []
        all_folder_ids = []
        superseded_thumbnails: dict[str, str] = {}
        excluded_paths = db_get_excluded_video_paths()

        for folder_path, folder_id, recursive in folder_data:
            try:
                all_folder_ids.append(folder_id)

                video_files = [
                    path
                    for path in video_util_get_videos_from_folder(
                        folder_path, recursive
                    )
                    if os.path.normcase(os.path.abspath(path)) not in excluded_paths
                ]

                if not video_files:
                    continue

                folder_path_to_id = {os.path.abspath(folder_path): folder_id}

                # What this folder already has indexed, so unchanged files are
                # left alone instead of being re-decoded into a fresh thumbnail.
                already_indexed = {
                    path: (thumbnail_path, image_util_parse_metadata(metadata))
                    for path, thumbnail_path, metadata in (
                        db_get_video_index_by_folder_ids([folder_id])
                    )
                }

                folder_video_records = video_util_prepare_video_records(
                    video_files, folder_path_to_id, already_indexed
                )
                superseded_thumbnails.update(
                    video_util_collect_superseded_thumbnails(
                        folder_video_records, already_indexed
                    )
                )
                all_video_records.extend(folder_video_records)

            except Exception as e:
                logger.error(f"Error processing folder {folder_path}: {e}")
                continue

        if all_folder_ids:
            video_util_remove_obsolete_videos(all_folder_ids)

        if all_video_records:
            written_records = db_bulk_upsert_videos(
                all_video_records, verify_sources=True
            )
            written_posters = {
                record.get("thumbnailPath") for record in written_records or []
            }
            video_util_remove_thumbnail_files(
                old_poster
                for new_poster, old_poster in superseded_thumbnails.items()
                if new_poster in written_posters
            )
            video_util_remove_thumbnail_files(
                record.get("thumbnailPath")
                for record in all_video_records
                if record.get("thumbnailPath") not in written_posters
            )
            return written_records is not None

        return True  # No videos to process is not an error
    except Exception as e:
        logger.error(f"Error processing folders: {e}")
        return False


def video_util_remove_thumbnail_files(
    thumbnail_paths: Iterable[Optional[str]],
) -> None:
    """Delete thumbnail files, tolerating ones that are already gone."""
    for thumbnail_path in thumbnail_paths:
        if not thumbnail_path or not os.path.exists(thumbnail_path):
            continue
        try:
            os.remove(thumbnail_path)
            logger.info(f"Removed thumbnail: {thumbnail_path}")
        except OSError as e:
            logger.error(f"Error removing thumbnail {thumbnail_path}: {e}")


def video_util_collect_superseded_thumbnails(
    records: List[VideoRecord], already_indexed: IndexedVideos
) -> dict[str, str]:
    """Map generated posters to the existing posters they would replace."""
    superseded = {}
    for record in records:
        new_thumbnail = record.get("thumbnailPath")
        # Regeneration failed, so the row keeps its existing poster
        if not new_thumbnail:
            continue

        old_thumbnail, _ = already_indexed.get(record["path"], (None, {}))
        if old_thumbnail and old_thumbnail != new_thumbnail:
            superseded[new_thumbnail] = old_thumbnail

    return superseded


def video_util_source_is_unchanged(
    video_path: str, stored_metadata: Mapping[str, Any]
) -> bool:
    """Compare a video against the size/mtime recorded when it was indexed."""
    try:
        stats = os.stat(video_path)
    except OSError:
        return False

    if stored_metadata.get("file_size") != stats.st_size:
        return False

    # Rows written before capture dates were read have no file_modified, and
    # their date_created is an mtime standing in for one. Treat them as
    # changed so the container gets read once and the date corrected.
    recorded_mtime = stored_metadata.get("file_modified")
    if recorded_mtime is None:
        return False

    if recorded_mtime != datetime.datetime.fromtimestamp(stats.st_mtime).isoformat():
        return False

    # A sidecar that arrives after the video leaves its size and mtime alone.
    # Only a date still standing in as the mtime can be improved by one.
    if stored_metadata.get("date_source") == DATE_SOURCE_FILESYSTEM:
        sidecar_dt, _, _ = takeout_sidecar_read(video_path)
        if sidecar_dt:
            return False

    return True


def video_util_prepare_video_records(
    video_files: List[str],
    folder_path_to_id: Dict[str, str],
    already_indexed: Optional[IndexedVideos] = None,
) -> List[VideoRecord]:
    """
    Prepare video records with thumbnails for database insertion.
    A failed thumbnail (undecodable codec) keeps the record with thumbnailPath=None.
    """
    already_indexed = already_indexed or {}
    video_records: List[VideoRecord] = []

    for video_path in video_files:
        folder_id = image_util_find_folder_id_for_image(video_path, folder_path_to_id)

        if not folder_id:
            continue  # Skip if no matching folder ID found

        existing_thumbnail, existing_metadata = already_indexed.get(
            video_path, (None, {})
        )

        # Untouched since it was indexed and its thumbnail is still on disk:
        # regenerating would orphan the old JPEG and re-decode for nothing.
        # A file swapped in at the same path fails the fingerprint and is redone.
        if (
            existing_thumbnail
            and os.path.exists(existing_thumbnail)
            and video_util_source_is_unchanged(video_path, existing_metadata)
        ):
            continue

        video_id = str(uuid.uuid4())
        thumbnail_name = f"thumbnail_{video_id}.jpg"
        thumbnail_path = os.path.abspath(
            os.path.join(THUMBNAIL_IMAGES_PATH, thumbnail_name)
        )

        # None when no poster frame could be grabbed.
        poster: Optional[str] = thumbnail_path

        # One capture serves both the poster frame and the metadata read
        capture = cv2.VideoCapture(video_path)
        try:
            if not video_util_generate_thumbnail(
                video_path, thumbnail_path, capture=capture
            ):
                poster = None

            metadata = video_util_extract_metadata(video_path, capture=capture)
        finally:
            capture.release()

        video_records.append(
            {
                "id": video_id,
                "path": video_path,
                "folder_id": folder_id,
                "thumbnailPath": poster,
                "metadata": json.dumps(metadata),
                "isTagged": False,
                # Only a real capture time, never the mtime standing in for
                # one. date_created keeps that so the UI still has a date.
                "captured_at": (
                    metadata.get("date_created")
                    if metadata.get("date_source") in TRUSTED_DATE_SOURCES
                    else None
                ),
            }
        )

    return video_records


def video_util_get_videos_from_folder(
    folder_path: str, recursive: bool = True
) -> List[str]:
    """Get all video files from a folder.

    Args:
        folder_path: Path to the folder to scan
        recursive: If True, scan subfolders recursively. If False, only scan direct children.

    Returns:
        List of video file paths
    """
    video_files = []

    if recursive:
        for root, _, files in os.walk(folder_path):
            for file in files:
                file_path = os.path.join(root, file)
                if video_util_is_valid_video(file_path):
                    video_files.append(file_path)
    else:
        try:
            for file in os.listdir(folder_path):
                file_path = os.path.join(folder_path, file)
                if os.path.isfile(file_path) and video_util_is_valid_video(file_path):
                    video_files.append(file_path)
        except OSError as e:
            logger.error(f"Error reading folder {folder_path}: {e}")

    return video_files


def video_util_is_valid_video(file_path: str) -> bool:
    """Check extension and non-empty size. No decode check here — thumbnail
    generation is the de facto decoder probe and its failure is non-fatal."""
    if Path(file_path).suffix.lower() not in VIDEO_EXTENSIONS:
        return False

    try:
        return os.path.getsize(file_path) > 0
    except OSError:
        return False


def video_util_generate_thumbnail(
    video_path: str,
    thumbnail_path: str,
    size: Tuple[int, int] = (600, 600),
    capture: Optional[cv2.VideoCapture] = None,
) -> bool:
    """Generate a poster-frame thumbnail for a single video.

    Pass an open `capture` to share one decoder with metadata extraction.
    """
    owns_capture = capture is None
    cap = capture
    try:
        if cap is None:
            cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            return False

        # Poster frame at ~1 second or 10% in, whichever is earlier
        fps = cap.get(cv2.CAP_PROP_FPS) or 0
        frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
        target = int(min(fps, frame_count * 0.1)) if fps > 0 and frame_count > 0 else 0

        if target > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, target)
        ret, frame = cap.read()
        if not ret and target > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ret, frame = cap.read()
        if not ret or frame is None:
            return False

        img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        img.thumbnail(size)
        img.save(thumbnail_path, "JPEG")  # Always save thumbnails as JPEG
        return True
    except Exception as e:
        logger.error(f"Error generating thumbnail for {video_path}: {e}")
        return False
    finally:
        if owns_capture and cap is not None:
            cap.release()


def _resolve_capture_date(video_path: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Best available capture time for a video, and where it came from.

    Ordered by what each source actually claims. The QuickTime creation date
    is the shutter time and carries its own UTC offset. A Takeout sidecar
    records when the video was taken, and survives a re-encode. The movie
    header only says when this file was written, so an edit overwrites it —
    still far better than an mtime, which a plain copy overwrites.
    """
    recorded, file_created = video_capture_date_candidates(video_path)
    if recorded:
        return recorded, DATE_SOURCE_CONTAINER

    sidecar, _, _ = takeout_sidecar_read(video_path)
    if sidecar:
        try:
            parsed = datetime.datetime.strptime(sidecar, "%Y:%m:%d %H:%M:%S")
            return parsed.isoformat(), DATE_SOURCE_SIDECAR
        except ValueError:
            pass

    if file_created:
        return file_created, DATE_SOURCE_CONTAINER
    return None, None


def video_util_extract_metadata(
    video_path: str, capture: Optional[cv2.VideoCapture] = None
) -> dict:
    """Extract metadata for a given video file (cv2 props + file stats).

    Pass an open `capture` to share one decoder with thumbnail generation.
    """
    metadata = {
        "name": os.path.basename(video_path),
        "date_created": None,
        "date_source": DATE_SOURCE_UNKNOWN,
        "file_modified": None,
        "width": 0,
        "height": 0,
        "duration": None,
        "fps": None,
        "file_location": video_path,
        "file_size": 0,
        "item_type": mimetypes.guess_type(video_path)[0] or "video/unknown",
    }

    try:
        stats = os.stat(video_path)
        metadata["file_size"] = stats.st_size
        # Kept in its own field. date_created used to double as the mtime
        # record, which meant a real capture date could not live there.
        metadata["file_modified"] = datetime.datetime.fromtimestamp(
            stats.st_mtime
        ).isoformat()
    except OSError as e:
        logger.error(f"Error reading file stats for {video_path}: {e}")
        return metadata

    captured_at, source = _resolve_capture_date(video_path)
    if captured_at is None:
        captured_at, source = metadata["file_modified"], DATE_SOURCE_FILESYSTEM
    metadata["date_created"] = captured_at
    metadata["date_source"] = source

    owns_capture = capture is None
    cap = capture
    try:
        if cap is None:
            cap = cv2.VideoCapture(video_path)
        if cap.isOpened():
            metadata["width"] = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            metadata["height"] = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            fps = cap.get(cv2.CAP_PROP_FPS) or 0
            frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
            if fps > 0:
                metadata["fps"] = round(fps, 3)
                if frame_count > 0:
                    metadata["duration"] = round(frame_count / fps, 3)
    except Exception as e:
        logger.error(f"Error extracting video metadata for {video_path}: {e}")
    finally:
        if owns_capture and cap is not None:
            cap.release()

    return metadata


def video_util_remove_obsolete_videos(folder_id_list: List[str]) -> int:
    """
    Remove obsolete videos that no longer exist in the filesystem.

    Args:
        folder_id_list: List of folder IDs to check for obsolete videos

    Returns:
        Number of obsolete videos removed
    """
    obsolete_videos = [
        video_id
        for video_id, video_path, _ in db_get_videos_by_folder_ids(folder_id_list)
        if not os.path.exists(video_path)
    ]
    deleted_videos = db_delete_videos(obsolete_videos)
    if not deleted_videos:
        return 0

    video_util_remove_thumbnail_files(deleted_videos.values())
    for video_id in deleted_videos:
        video_util_remove_frame_directory(video_id)
    return len(deleted_videos)


class DeleteVideosResult(TypedDict):
    deleted_ids: List[str]
    failed_paths: List[str]


def video_util_delete_videos(
    video_ids: List[str], delete_from_device: bool = False
) -> DeleteVideosResult:
    """Remove indexed videos, keeping the original files for gallery-only deletion."""
    videos = db_get_videos_by_ids(list(dict.fromkeys(video_ids)))
    failed_paths: List[str] = []
    deletable = []

    for video in videos:
        if delete_from_device and image_util_remove_files([video["path"]]):
            failed_paths.append(video["path"])
        else:
            deletable.append(video)

    deleted_videos = db_delete_videos(
        [video["id"] for video in deletable], exclude_paths=not delete_from_device
    )
    if deleted_videos is None:
        failed_paths.extend(video["path"] for video in deletable)
        return {"deleted_ids": [], "failed_paths": failed_paths}

    # The frame rows cascade in SQLite, but their JPEGs and posters need cleanup.
    video_util_remove_thumbnail_files(deleted_videos.values())
    for video_id in deleted_videos:
        video_util_remove_frame_directory(video_id)

    if deleted_videos:
        try:
            from app.utils.memory_curator import memory_curator_prune_empty

            memory_curator_prune_empty()
        except Exception:
            logger.exception("Failed to prune empty memories after video delete")

    return {"deleted_ids": list(deleted_videos), "failed_paths": failed_paths}


# ============================================================================
# KEYFRAME SAMPLING - AI tagging without per-frame inference
# ============================================================================


def video_util_frame_directory(video_id: str) -> str:
    """Where a video's sampled keyframe JPEGs live."""
    return os.path.join(VIDEO_FRAMES_PATH, video_id)


def video_util_remove_frame_directory(video_id: str) -> None:
    frame_dir = video_util_frame_directory(video_id)
    if os.path.isdir(frame_dir):
        try:
            shutil.rmtree(frame_dir)
        except OSError as e:
            logger.error(f"Error removing frame directory {frame_dir}: {e}")


def video_util_get_frame_interval() -> float:
    """The user's keyframe interval, falling back to the configured default."""
    from app.config.settings import VIDEO_FRAME_INTERVAL_SECONDS
    from app.database.metadata import db_get_metadata

    try:
        metadata = db_get_metadata() or {}
        interval = metadata.get("user_preferences", {}).get("Video_Frame_Interval")
        if interval is not None:
            return float(interval)
    except Exception as e:
        logger.warning(f"Could not read frame interval preference: {e}")

    return VIDEO_FRAME_INTERVAL_SECONDS


def video_util_face_detection_enabled() -> bool:
    """Whether to look for people in keyframes -- opt-in from Settings, since
    it runs a second detector over every keyframe showing a person."""
    from app.config.settings import VIDEO_FACE_DETECTION
    from app.database.metadata import db_get_metadata

    try:
        metadata = db_get_metadata() or {}
        enabled = metadata.get("user_preferences", {}).get("Video_Face_Detection")
        if enabled is not None:
            return bool(enabled)
    except Exception as e:
        logger.warning(f"Could not read video face detection preference: {e}")

    return VIDEO_FACE_DETECTION


def video_util_sample_frame_timestamps(
    duration: Optional[float], interval: float, max_frames: int
) -> List[float]:
    """Timestamps (seconds) to sample a video at.

    Frames land at chunk midpoints -- the start of a video is often a black
    leader frame, and a midpoint is the most representative moment of the
    chunk it stands for. Videos long enough to exceed max_frames get their
    interval stretched rather than their frame count grown, so inference cost
    per video is bounded regardless of length.
    """
    if not duration or duration <= 0 or interval <= 0:
        return [0.0]

    effective_interval = max(interval, duration / max_frames)
    if duration <= effective_interval:
        return [duration / 2]

    timestamps: List[float] = []
    position = effective_interval / 2
    while position < duration and len(timestamps) < max_frames:
        timestamps.append(round(position, 3))
        position += effective_interval

    return timestamps or [duration / 2]


def video_util_extract_video_frames(
    video_id: str, video_path: str, interval: float
) -> List[dict]:
    """Sample a video into keyframe JPEGs on disk.

    Seeks to each timestamp rather than decoding sequentially -- that's what
    keeps a two-hour video affordable. Returns frame records ready for
    db_bulk_insert_video_frames; a frame that won't decode is skipped, not
    fatal.
    """
    from app.config.settings import (
        VIDEO_FRAME_MAX_DIMENSION,
        VIDEO_MAX_FRAMES_PER_VIDEO,
    )

    frame_dir = video_util_frame_directory(video_id)
    # Start from a clean sample: a re-tag must not mix frames from a previous
    # interval into the new set.
    video_util_remove_frame_directory(video_id)

    capture = cv2.VideoCapture(video_path)
    try:
        if not capture.isOpened():
            logger.warning(f"Could not open video for frame sampling: {video_path}")
            return []

        fps = capture.get(cv2.CAP_PROP_FPS) or 0
        frame_count = capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0
        duration = frame_count / fps if fps > 0 and frame_count > 0 else None

        timestamps = video_util_sample_frame_timestamps(
            duration, interval, VIDEO_MAX_FRAMES_PER_VIDEO
        )

        os.makedirs(frame_dir, exist_ok=True)

        frame_records = []
        for index, timestamp in enumerate(timestamps):
            capture.set(cv2.CAP_PROP_POS_MSEC, timestamp * 1000)
            ret, frame = capture.read()
            if not ret or frame is None:
                continue

            frame_path = os.path.abspath(
                os.path.join(frame_dir, f"frame_{index:04d}.jpg")
            )
            try:
                img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                img.thumbnail((VIDEO_FRAME_MAX_DIMENSION, VIDEO_FRAME_MAX_DIMENSION))
                img.save(frame_path, "JPEG", quality=85)
            except Exception as e:
                logger.error(f"Error saving frame {index} of {video_path}: {e}")
                continue

            frame_records.append(
                {
                    "id": str(uuid.uuid4()),
                    "video_id": video_id,
                    "frame_path": frame_path,
                    "timestamp_sec": timestamp,
                    "frame_index": index,
                }
            )

        return frame_records
    except Exception as e:
        logger.error(f"Error sampling frames for {video_path}: {e}")
        return []
    finally:
        capture.release()


def video_util_aggregate_frame_classes(
    frame_class_ids: List[List[int]],
    min_support: int,
    frame_scores: Optional[List[Optional[Dict[int, float]]]] = None,
    single_frame_min_confidence: float = 0.6,
) -> List[Tuple[int, int]]:
    """Roll per-frame detections up to video-level (class_id, frame_count).

    A class is only kept if it was seen in enough frames -- one detection in
    one unlucky keyframe describes the frame, not the video. Videos too short
    to have that many frames fall back to a support of 1, requiring a stricter
    confidence when per-frame scores are available.
    """
    if not frame_class_ids:
        return []

    counts: Dict[int, int] = {}
    max_scores: Dict[int, float] = {}
    for idx, class_ids in enumerate(frame_class_ids):
        scores = frame_scores[idx] if frame_scores and idx < len(frame_scores) else None
        for class_id in set(class_ids or []):
            counts[class_id] = counts.get(class_id, 0) + 1
            if scores and class_id in scores:
                score = scores[class_id]
                if score > max_scores.get(class_id, -1.0):
                    max_scores[class_id] = score

    required = min_support if len(frame_class_ids) >= min_support + 1 else 1
    results: List[Tuple[int, int]] = []
    for class_id, count in counts.items():
        if count < required:
            continue
        if (
            count == 1
            and required == 1
            and frame_scores is not None
            and class_id in max_scores
            and max_scores[class_id] < single_frame_min_confidence
        ):
            continue
        results.append((class_id, count))
    return sorted(results, key=lambda pair: (-pair[1], pair[0]))


class VideoFace(TypedDict):
    """A face found in one keyframe, before it is stored."""

    frame_id: str
    embedding: np.ndarray  # L2-normalised FaceNet vector
    bbox: Dict[str, int]  # in keyframe pixels
    confidence: float


def video_util_detect_video_faces(
    face_detector: FaceDetector,
    frames: List[dict],
    frame_class_ids: List[List[int]],
) -> List[VideoFace]:
    """Faces in every keyframe YOLO saw a person in. Gated per frame, not on the
    video's person tag, which needs VIDEO_TAG_MIN_FRAME_SUPPORT frames to exist.
    """
    faces: List[VideoFace] = []
    for frame, class_ids in zip(frames, frame_class_ids):
        if 0 not in class_ids:
            continue
        result = face_detector.detect_faces(frame["frame_path"])
        if not result:
            continue
        for embedding, bbox, confidence in zip(
            result["embeddings"], result["bboxes"], result["confidences"]
        ):
            faces.append(
                VideoFace(
                    frame_id=frame["id"],
                    embedding=embedding,
                    bbox=bbox,
                    confidence=confidence,
                )
            )
    return faces


def video_util_select_video_faces(
    faces: List[VideoFace], dedupe_threshold: float, max_faces: int
) -> List[VideoFace]:
    """The faces worth storing for one video, highest confidence first.

    A face nearly identical to one already kept is the same person in a
    neighbouring keyframe and adds nothing to clustering.
    """
    kept: List[VideoFace] = []
    for face in sorted(faces, key=lambda f: -f["confidence"]):
        if len(kept) >= max_faces:
            break
        # FaceNet embeddings are L2-normalised, so the dot product is the cosine.
        if any(
            float(np.dot(face["embedding"], other["embedding"])) >= dedupe_threshold
            for other in kept
        ):
            continue
        kept.append(face)
    return kept


def video_util_expected_frame_dimension(metadata: Mapping[str, Any]) -> int:
    """The longest side a keyframe of this video should have. A source smaller
    than the cap can never reach it, so its frames are already current."""
    from app.config.settings import VIDEO_FRAME_MAX_DIMENSION

    source = max(int(metadata.get("width") or 0), int(metadata.get("height") or 0))
    if not source:
        return VIDEO_FRAME_MAX_DIMENSION
    return min(source, VIDEO_FRAME_MAX_DIMENSION)


def video_util_frame_needs_refresh(
    frame_path: Optional[str], expected_dimension: int
) -> bool:
    """Whether a stored keyframe has to be sampled again: it was purged, its
    file is gone, or it was written smaller than the source allows -- which is
    what leaves its faces too small to embed.
    """
    if not frame_path or not os.path.exists(frame_path):
        return True
    try:
        # Lazy open: this reads the JPEG header, not the pixels.
        with Image.open(frame_path) as image:
            return max(image.size) < expected_dimension
    except Exception as e:
        logger.warning(f"Could not read keyframe {frame_path}, re-sampling it: {e}")
        return True


def video_util_refresh_frame_images(
    video_id: str,
    video_path: str,
    frames: List[dict],
    expected_dimension: int,
) -> List[dict]:
    """Re-sample the stale keyframes among `frames`, writing each back over its
    own path, and return the ones now readable on disk.

    Frame rows, ids and timestamps are left alone, so the SigLIP2 embeddings
    hanging off them survive -- a re-tag would throw all of that away.
    """
    from app.database.video_frames import db_set_video_frame_paths

    stale = {
        frame["id"]
        for frame in frames
        if video_util_frame_needs_refresh(frame["frame_path"], expected_dimension)
    }
    if not stale:
        return frames

    frame_dir = video_util_frame_directory(video_id)
    os.makedirs(frame_dir, exist_ok=True)

    capture = cv2.VideoCapture(video_path)
    try:
        if not capture.isOpened():
            logger.warning(f"Could not open video to re-sample frames: {video_path}")
            # Whatever is already on disk is still worth looking at.
            return [frame for frame in frames if frame["id"] not in stale]

        usable = []
        restored = []
        for frame in frames:
            if frame["id"] not in stale:
                usable.append(frame)
                continue

            # A purged frame has no path of its own left to write back to.
            frame_path = frame["frame_path"] or os.path.abspath(
                os.path.join(frame_dir, f"frame_{frame['frame_index']:04d}.jpg")
            )
            capture.set(cv2.CAP_PROP_POS_MSEC, (frame["timestamp_sec"] or 0.0) * 1000)
            ret, image = capture.read()
            if not ret or image is None:
                continue

            try:
                img = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
                # Never upscales, so this matches what the sampler would write.
                img.thumbnail((expected_dimension, expected_dimension))
                img.save(frame_path, "JPEG", quality=85)
            except Exception as e:
                logger.error(f"Error re-sampling frame of {video_path}: {e}")
                continue

            if not frame["frame_path"]:
                restored.append((frame["id"], frame_path))
            usable.append({**frame, "frame_path": frame_path})

        db_set_video_frame_paths(restored)
        return usable
    finally:
        capture.release()


def video_util_backfill_video_faces() -> int:
    """Find people in videos that were tagged before face detection was on.

    Keyframes are classified as they already sit on disk and only the ones
    showing a person are sampled again at full resolution: YOLO letterboxes to
    its own input size, so the stored resolution decides whether a face can be
    embedded, not whether a person is found.
    """
    from app.config.settings import (
        VIDEO_FACE_DEDUPE_THRESHOLD,
        VIDEO_MAX_FACES_PER_VIDEO,
    )
    from app.database.faces import (
        db_delete_keyframe_faces_for_video,
        db_insert_face_embeddings,
    )
    from app.database.video_frames import (
        db_get_frames_for_video,
        db_get_videos_needing_face_scan,
        db_mark_videos_faces_scanned,
    )
    from app.models.FaceDetector import FaceDetector
    from app.models.ObjectClassifier import ObjectClassifier

    if not video_util_face_detection_enabled():
        return 0

    try:
        videos = db_get_videos_needing_face_scan()
        if not videos:
            return 0

        object_classifier = ObjectClassifier()
        face_detector = FaceDetector()
        scanned = 0
        total_faces = 0
        failed: List[str] = []

        try:
            for video in videos:
                video_id = video["id"]
                try:
                    frames = db_get_frames_for_video(video_id)
                    if not frames:
                        # Nothing was ever sampled, so there is nothing to look at
                        # -- but don't re-probe the file on every pass either.
                        db_mark_videos_faces_scanned([video_id])
                        scanned += 1
                        continue

                    expected_dimension = video_util_expected_frame_dimension(
                        image_util_parse_metadata(video["metadata"])
                    )
                    # A purged cache leaves nothing to classify, so there is no way
                    # to tell which frames are worth sampling: all of them are.
                    if any(not frame["frame_path"] for frame in frames):
                        frames = video_util_refresh_frame_images(
                            video_id, video["path"], frames, expected_dimension
                        )

                    classes_by_frame = {
                        frame["id"]: object_classifier.get_classes(frame["frame_path"])
                        or []
                        for frame in frames
                        if frame["frame_path"]
                    }
                    person_frames = video_util_refresh_frame_images(
                        video_id,
                        video["path"],
                        [
                            frame
                            for frame in frames
                            if 0 in classes_by_frame.get(frame["id"], [])
                        ],
                        expected_dimension,
                    )

                    faces = video_util_select_video_faces(
                        video_util_detect_video_faces(
                            face_detector,
                            person_frames,
                            [classes_by_frame[frame["id"]] for frame in person_frames],
                        ),
                        VIDEO_FACE_DEDUPE_THRESHOLD,
                        VIDEO_MAX_FACES_PER_VIDEO,
                    )

                    # Clean first: a scan killed part-way through this video would
                    # otherwise have its faces stored twice on the retry.
                    db_delete_keyframe_faces_for_video(video_id)
                    try:
                        for face in faces:
                            db_insert_face_embeddings(
                                None,
                                face["embedding"],
                                confidence=face["confidence"],
                                bbox=face["bbox"],
                                frame_id=face["frame_id"],
                            )
                    except sqlite3.IntegrityError:
                        # The video can be deleted during inference, cascading its
                        # keyframes away and failing the faces FK; skip it.
                        logger.info(
                            f"Video {video_id} was removed during the face scan"
                        )
                        continue

                    db_mark_videos_faces_scanned([video_id])
                    scanned += 1
                    total_faces += len(faces)
                except Exception:
                    # One bad video must not stop every video queued behind it
                    logger.exception(f"Face scan failed for video {video_id}")
                    failed.append(video_id)
        finally:
            object_classifier.close()
            face_detector.close()

        logger.info(
            f"Video face scan complete. Videos: {scanned}/{len(videos)}, "
            f"Faces stored: {total_faces}"
        )
        if failed:
            logger.warning(f"{len(failed)} video(s) failed the face scan: {failed}")
        return scanned
    except Exception as e:
        logger.error(f"Error scanning videos for faces: {e}")
        return 0


def video_util_process_untagged_videos() -> bool:
    """Sample, object-tag and face-detect every untagged video in AI-tagging
    folders."""
    from app.config.settings import (
        VIDEO_FACE_DEDUPE_THRESHOLD,
        VIDEO_MAX_FACES_PER_VIDEO,
        VIDEO_TAG_MIN_FRAME_SUPPORT,
        VIDEO_TAG_SINGLE_FRAME_CONFIDENCE,
    )
    from app.database.faces import db_insert_face_embeddings
    from app.database.video_frames import (
        db_bulk_insert_video_frames,
        db_delete_frames_for_videos,
        db_get_untagged_videos,
        db_mark_videos_faces_scanned,
        db_mark_videos_tagged,
        db_write_video_classes,
    )
    from app.models.FaceDetector import FaceDetector
    from app.models.ObjectClassifier import ObjectClassifier

    try:
        untagged_videos = db_get_untagged_videos()
        if not untagged_videos:
            return True

        interval = video_util_get_frame_interval()
        object_classifier = ObjectClassifier()
        face_detector = FaceDetector() if video_util_face_detection_enabled() else None
        total_frames = 0
        total_faces = 0
        failed: List[str] = []

        try:
            for video in untagged_videos:
                video_id = video["id"]
                try:
                    frames = video_util_extract_video_frames(
                        video_id, video["path"], interval
                    )

                    if not frames:
                        # Undecodable files are still marked tagged, otherwise
                        # every folder sync retries them forever.
                        logger.warning(
                            f"No frames sampled from {video['path']}; tagging as empty"
                        )
                        db_mark_videos_tagged([video_id])
                        if face_detector is not None:
                            db_mark_videos_faces_scanned([video_id])
                        continue

                    db_delete_frames_for_videos([video_id])
                    if not db_bulk_insert_video_frames(frames):
                        video_util_remove_frame_directory(video_id)
                        continue
                    total_frames += len(frames)

                    frame_class_ids: List[List[int]] = []
                    frame_scores: List[Optional[Dict[int, float]]] = []
                    use_scores = hasattr(
                        type(object_classifier), "get_classes_with_scores"
                    )
                    for frame in frames:
                        if use_scores:
                            result = object_classifier.get_classes_with_scores(
                                frame["frame_path"]
                            )
                            if result is None:
                                frame_class_ids.append([])
                                frame_scores.append(None)
                            else:
                                frame_class_ids.append(result[0])
                                frame_scores.append(result[1])
                        else:
                            frame_class_ids.append(
                                object_classifier.get_classes(frame["frame_path"]) or []
                            )
                            frame_scores.append(None)

                    # Re-tags start clean: deleting the old frames above cascaded
                    # their faces away, so these never pile up on an existing set.
                    faces: List[VideoFace] = []
                    if face_detector is not None:
                        faces = video_util_select_video_faces(
                            video_util_detect_video_faces(
                                face_detector, frames, frame_class_ids
                            ),
                            VIDEO_FACE_DEDUPE_THRESHOLD,
                            VIDEO_MAX_FACES_PER_VIDEO,
                        )
                    try:
                        for face in faces:
                            db_insert_face_embeddings(
                                None,
                                face["embedding"],
                                confidence=face["confidence"],
                                bbox=face["bbox"],
                                frame_id=face["frame_id"],
                            )
                    except sqlite3.IntegrityError:
                        # The video can be deleted during inference, cascading its
                        # keyframes away and failing the faces FK; skip it.
                        logger.info(f"Video {video_id} was removed during tagging")
                        continue
                    total_faces += len(faces)

                    db_write_video_classes(
                        video_id,
                        video_util_aggregate_frame_classes(
                            frame_class_ids,
                            VIDEO_TAG_MIN_FRAME_SUPPORT,
                            frame_scores=frame_scores
                            if any(s is not None for s in frame_scores)
                            else None,
                            single_frame_min_confidence=VIDEO_TAG_SINGLE_FRAME_CONFIDENCE,
                        ),
                    )
                    db_mark_videos_tagged([video_id])
                    # Only when the detector ran: leaving this clear is what lets
                    # a later scan pick the video up once the setting is turned on.
                    if face_detector is not None:
                        db_mark_videos_faces_scanned([video_id])
                except Exception:
                    # One bad video must not stop every video queued behind it
                    logger.exception(f"Tagging failed for video {video_id}")
                    failed.append(video_id)
        finally:
            object_classifier.close()
            if face_detector is not None:
                face_detector.close()

        logger.info(
            f"Video tagging pass complete. Videos: {len(untagged_videos)}, "
            f"Frames sampled: {total_frames}, Faces stored: {total_faces}, "
            f"Interval: {interval}s"
        )
        if failed:
            logger.warning(f"{len(failed)} video(s) failed tagging: {failed}")
            return False
        return True
    except Exception as e:
        logger.error(f"Error processing untagged videos: {e}")
        return False


def video_util_process_unembedded_frames() -> None:
    """Embed sampled keyframes with SigLIP2 -- the video counterpart of
    image_util_process_unembedded_images."""
    import time

    import numpy as np

    from app.config.settings import (
        SIGLIP2_ACTIVE_CHECKPOINT,
        SIGLIP2_SCORING_METADATA,
        SIGLIP2_EMBED_BATCH_SIZE,
    )
    from app.database.video_frames import (
        db_get_unembedded_video_frames,
        db_mark_video_frames_embedded,
        db_upsert_video_frame_embeddings,
    )
    from app.models.model_registry import get_siglip2_registry_keys, get_model_path
    from app.models.SigLIP2Vision import SigLIP2Vision
    from app.utils.SigLIP import siglip_util_preprocess_image

    try:
        vision_key, _ = get_siglip2_registry_keys(SIGLIP2_ACTIVE_CHECKPOINT)
        vision_model_path = get_model_path(vision_key)
        if not os.path.exists(vision_model_path):
            logger.info(
                "SigLIP2 vision model not installed; skipping frame embedding pass"
            )
            return

        unembedded_frames = db_get_unembedded_video_frames()
        if not unembedded_frames:
            return

        metadata = SIGLIP2_SCORING_METADATA[SIGLIP2_ACTIVE_CHECKPOINT]
        resolution = metadata["input_resolution"]
        model_version = metadata["model_version"]

        vision_model = SigLIP2Vision(vision_model_path)
        try:
            total_frames = len(unembedded_frames)
            embedded_count = 0
            corrupt_count = 0
            start_time = time.time()

            for i in range(0, total_frames, SIGLIP2_EMBED_BATCH_SIZE):
                batch = unembedded_frames[i : i + SIGLIP2_EMBED_BATCH_SIZE]

                good_arrays = []
                good_ids = []

                for frame in batch:
                    preprocessed = siglip_util_preprocess_image(
                        frame["frame_path"], resolution
                    )
                    if preprocessed is None:
                        corrupt_count += 1
                        continue

                    good_arrays.append(preprocessed)
                    good_ids.append(frame["id"])

                if not good_arrays:
                    continue

                stacked = np.stack(good_arrays)  # [N, 3, R, R]
                embeddings = vision_model.get_embedding(stacked)  # [N, D]

                db_upsert_video_frame_embeddings(
                    [
                        (good_ids[idx], model_version, emb)
                        for idx, emb in enumerate(embeddings)
                    ]
                )
                embedded_count += len(good_arrays)

                # Only frames that actually got an embedding row, so a frame
                # that fails to decode is retried next pass.
                db_mark_video_frames_embedded(good_ids)

            elapsed = time.time() - start_time
            logger.info(
                f"Video frame embedding pass complete. Total: {total_frames}, "
                f"Embedded: {embedded_count}, Corrupt: {corrupt_count}, "
                f"Elapsed: {elapsed:.2f}s"
            )
        finally:
            vision_model.close()

    except Exception as e:
        logger.error(f"Error embedding video frames: {e}")


def video_util_purge_frame_cache() -> int:
    """Delete the keyframe JPEGs and return the bytes reclaimed.

    Frame rows and their embeddings survive, so tags and semantic search keep
    working -- only a re-tag would need the frames extracted again.
    """
    from app.database.video_frames import db_clear_frame_paths

    reclaimed = 0
    if os.path.isdir(VIDEO_FRAMES_PATH):
        for root, _, files in os.walk(VIDEO_FRAMES_PATH):
            for file in files:
                try:
                    reclaimed += os.path.getsize(os.path.join(root, file))
                except OSError:
                    continue
        try:
            shutil.rmtree(VIDEO_FRAMES_PATH)
        except OSError as e:
            logger.error(f"Error purging frame cache: {e}")
            return 0

    db_clear_frame_paths()
    logger.info(f"Purged video frame cache, reclaimed {reclaimed} bytes")
    return reclaimed
