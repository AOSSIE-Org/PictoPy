from __future__ import annotations

import datetime
import json
import logging
import os
import sqlite3
import stat
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from PIL import ExifTags, Image

from app.config.settings import THUMBNAIL_IMAGES_PATH, SUPPORTED_IMAGE_EXTENSIONS
from app.database.images import (
    FolderId,
    ImageRecord,
    ImageSyncState,
    UntaggedImageRecord,
    db_bulk_insert_images,
    db_delete_images_by_ids,
    db_exclude_and_delete_images,
    db_get_excluded_image_paths,
    db_get_image_sync_state_by_folder_ids,
    db_get_images_by_folder_ids,
    db_get_images_by_ids,
    db_get_untagged_images,
    db_insert_image_classes_batch,
    db_update_image_tagged_status,
)
from app.database.faces import db_insert_face_embeddings_by_image_id
from app.logging.setup_logging import get_logger
from app.models.FaceDetector import FaceDetector
from app.models.ObjectClassifier import ObjectClassifier
from app.utils.extract_location_metadata import (
    DATE_SOURCE_EXIF,
    DATE_SOURCE_FILESYSTEM,
    DATE_SOURCE_SIDECAR,
    DATE_SOURCE_UNKNOWN,
    MetadataExtractor,
)
from app.utils.takeout_sidecar import takeout_sidecar_read

logger = get_logger(__name__)

GPS_INFO_TAG = 34853
EXIF_IFD_POINTER = 0x8769

CAPTURE_DATE_TAGS = (
    "DateTimeOriginal",
    "DateTimeDigitized",
    "DateTime",
)


def image_util_process_folder_images(
    folder_data: List[Tuple[str, FolderId, bool]],
) -> bool:
    """Process image folders without deleting records after incomplete scans."""
    try:
        os.makedirs(THUMBNAIL_IMAGES_PATH, exist_ok=True)

        all_image_records = []
        successfully_scanned_folder_ids = []
        folder_paths_by_id = {}
        scan_failed = False

        known_state = db_get_image_sync_state_by_folder_ids(
            [folder_id for _, folder_id, _ in folder_data]
        )
        excluded_paths = db_get_excluded_image_paths()

        for folder_path, folder_id, recursive in folder_data:
            try:
                image_files = image_util_get_images_from_folder(
                    folder_path,
                    recursive,
                )

                image_files = [
                    path
                    for path in image_files
                    if os.path.normcase(os.path.abspath(path)) not in excluded_paths
                ]

                folder_path_to_id = {
                    os.path.abspath(folder_path): folder_id,
                }

                folder_image_records = image_util_prepare_image_records(
                    image_files,
                    folder_path_to_id,
                    known_state,
                )

                all_image_records.extend(folder_image_records)

                folder_paths_by_id[folder_id] = folder_path
                successfully_scanned_folder_ids.append(folder_id)

            except Exception:
                scan_failed = True
                logger.exception(
                    "Error processing image folder %s",
                    folder_path,
                )

        if successfully_scanned_folder_ids:
            image_util_remove_obsolete_images(
                successfully_scanned_folder_ids,
                folder_paths_by_id,
            )

        if all_image_records:
            insert_success = db_bulk_insert_images(all_image_records)
            return bool(insert_success) and not scan_failed

        return not scan_failed

    except Exception:
        logger.exception("Error processing image folders")
        return False


def image_util_process_untagged_images() -> bool:
    """Process all untagged images in folders with AI tagging enabled."""
    try:
        untagged_images = db_get_untagged_images()

        if not untagged_images:
            return True

        image_util_classify_and_face_detect_images(untagged_images)
        return True

    except Exception:
        logger.exception("Error processing untagged images")
        return False


def image_util_process_unembedded_images() -> None:
    from app.config.settings import (
        SIGLIP2_ACTIVE_CHECKPOINT,
        SIGLIP2_EMBED_BATCH_SIZE,
        SIGLIP2_SCORING_METADATA,
    )
    from app.database.image_embeddings import db_upsert_image_embeddings
    from app.database.images import (
        db_get_unembedded_images,
        db_mark_images_embedded,
    )
    from app.models.SigLIP2Vision import SigLIP2Vision
    from app.models.model_registry import (
        get_model_path,
        get_siglip2_registry_keys,
    )
    from app.utils.SigLIP import siglip_util_preprocess_image

    import time
    import numpy as np

    try:
        vision_key, _ = get_siglip2_registry_keys(SIGLIP2_ACTIVE_CHECKPOINT)
        vision_model_path = get_model_path(vision_key)

        if not os.path.exists(vision_model_path):
            logger.info("SigLIP2 vision model not installed; skipping embedding pass")
            return

        unembedded_images = db_get_unembedded_images()

        if not unembedded_images:
            return

        metadata = SIGLIP2_SCORING_METADATA[SIGLIP2_ACTIVE_CHECKPOINT]
        resolution = metadata["input_resolution"]
        model_version = metadata["model_version"]

        vision_model = SigLIP2Vision(vision_model_path)

        try:
            total_images = len(unembedded_images)
            embedded_count = 0
            corrupt_count = 0
            start_time = time.time()

            for i in range(
                0,
                total_images,
                SIGLIP2_EMBED_BATCH_SIZE,
            ):
                batch = unembedded_images[i : i + SIGLIP2_EMBED_BATCH_SIZE]

                good_arrays = []
                good_ids = []

                for image in batch:
                    image_id = image["id"]
                    image_path = image["path"]

                    preprocessed = siglip_util_preprocess_image(
                        image_path,
                        resolution,
                    )

                    if preprocessed is None:
                        corrupt_count += 1
                        continue

                    good_arrays.append(preprocessed)
                    good_ids.append(image_id)

                if good_arrays:
                    stacked = np.stack(good_arrays)
                    embeddings = vision_model.get_embedding(stacked)

                    rows = [
                        (good_ids[idx], model_version, embedding)
                        for idx, embedding in enumerate(embeddings)
                    ]

                    db_upsert_image_embeddings(rows)
                    embedded_count += len(good_arrays)

                    db_mark_images_embedded(good_ids)

            elapsed = time.time() - start_time

            logger.info(
                "SigLIP2 embedding pass complete. "
                "Total: %s, Embedded: %s, Corrupt: %s, Elapsed: %.2fs",
                total_images,
                embedded_count,
                corrupt_count,
                elapsed,
            )

        finally:
            vision_model.close()

    except Exception:
        logger.exception("Error processing unembedded images")


def image_util_classify_and_face_detect_images(
    untagged_images: List[UntaggedImageRecord],
) -> int:
    """Classify untagged images and detect faces if applicable."""
    object_classifier = ObjectClassifier()
    face_detector = FaceDetector()
    total_faces_skipped = 0

    try:
        for image in untagged_images:
            image_path = image["path"]
            image_id = image["id"]

            classes = object_classifier.get_classes(image_path)

            if classes:
                image_class_pairs = [(image_id, class_id) for class_id in classes]

                logger.debug(
                    "Image-class pairs: %s",
                    image_class_pairs,
                )

                db_insert_image_classes_batch(image_class_pairs)

            if classes and 0 in classes:
                result = face_detector.detect_faces(image_path)

                if result and result["embeddings"]:
                    try:
                        db_insert_face_embeddings_by_image_id(
                            image_id,
                            result["embeddings"],
                            confidence=result["confidences"],
                            bbox=result["bboxes"],
                        )
                    except sqlite3.IntegrityError:
                        logger.info(
                            "Image %s was removed during tagging; skipping",
                            image_id,
                        )
                        continue

                if result:
                    total_faces_skipped += result["faces_skipped"]

            db_update_image_tagged_status(image_id, True)

    finally:
        object_classifier.close()
        face_detector.close()

    return total_faces_skipped


def image_util_is_unchanged(
    image_path: str,
    recorded: Optional[ImageSyncState],
) -> bool:
    """Return whether the file and thumbnail match the last recorded scan."""
    if not recorded:
        return False

    recorded_size = recorded.get("file_size")
    recorded_mtime = recorded.get("file_mtime")

    if recorded_size is None or recorded_mtime is None:
        return False

    try:
        stats = os.stat(image_path)
    except FileNotFoundError:
        return False
    except OSError:
        raise

    if stats.st_size != recorded_size or int(stats.st_mtime) != recorded_mtime:
        return False

    if recorded.get("date_source") == DATE_SOURCE_FILESYSTEM:
        sidecar_dt, _, _ = takeout_sidecar_read(image_path)

        if sidecar_dt:
            return False

    thumbnail_path = recorded.get("thumbnailPath")

    if not thumbnail_path:
        return False

    try:
        return os.path.getsize(thumbnail_path) > 0
    except FileNotFoundError:
        return False
    except OSError:
        raise


def image_util_prepare_image_records(
    image_files: List[str],
    folder_path_to_id: Dict[str, FolderId],
    known_state: Optional[Dict[str, ImageSyncState]] = None,
) -> List[ImageRecord]:
    """Prepare image records and thumbnails, rolling back on failure."""
    image_records = []
    generated_thumbnails = []
    extractor = MetadataExtractor()
    known_state = known_state or {}
    skipped = 0

    try:
        for image_path in image_files:
            folder_id = image_util_find_folder_id_for_image(
                image_path,
                folder_path_to_id,
            )

            if not folder_id:
                continue

            recorded = known_state.get(os.path.normcase(os.path.abspath(image_path)))

            if image_util_is_unchanged(image_path, recorded):
                skipped += 1
                continue

            image_id = str(uuid.uuid4())
            thumbnail_name = f"thumbnail_{image_id}.jpg"
            thumbnail_path = os.path.abspath(
                os.path.join(THUMBNAIL_IMAGES_PATH, thumbnail_name)
            )

            if not image_util_generate_thumbnail(image_path, thumbnail_path):
                continue

            generated_thumbnails.append(thumbnail_path)

            metadata = image_util_extract_metadata(image_path)

            logger.debug(
                "Extracted metadata for %s: %s",
                image_path,
                metadata,
            )

            metadata_json = json.dumps(metadata)
            latitude = None
            longitude = None
            captured_at = None

            try:
                latitude, longitude, captured_at = extractor.extract_all(metadata_json)

                if latitude is not None and longitude is not None:
                    logger.info(
                        "GPS extracted for %s: (%s, %s)",
                        os.path.basename(image_path),
                        latitude,
                        longitude,
                    )

                if captured_at:
                    logger.debug(
                        "Date extracted for %s: %s",
                        os.path.basename(image_path),
                        captured_at,
                    )

            except Exception:
                logger.warning(
                    "GPS extraction failed for %s",
                    os.path.basename(image_path),
                    exc_info=True,
                )

            image_record: ImageRecord = {
                "id": image_id,
                "path": image_path,
                "folder_id": folder_id,
                "thumbnailPath": thumbnail_path,
                "metadata": metadata_json,
                "isTagged": False,
                "isEmbedded": False,
                "latitude": latitude,
                "longitude": longitude,
                "captured_at": (
                    captured_at.isoformat()
                    if isinstance(captured_at, datetime.datetime)
                    else captured_at
                ),
            }

            image_records.append(image_record)

    except Exception:
        image_util_remove_files(generated_thumbnails)
        raise

    if skipped:
        logger.info(
            "Skipped %s unchanged image(s) during rescan",
            skipped,
        )

    return image_records


def image_util_get_images_from_folder(
    folder_path: str,
    recursive: bool = True,
) -> List[str]:
    """Get image files from a folder, propagating filesystem errors."""
    image_files = []

    if recursive:

        def raise_walk_error(error):
            raise error

        for root, _, files in os.walk(
            folder_path,
            onerror=raise_walk_error,
        ):
            for file in files:
                file_path = os.path.join(root, file)
                file_stat = os.stat(file_path)

                if stat.S_ISREG(file_stat.st_mode) and image_util_is_valid_image(
                    file_path
                ):
                    image_files.append(file_path)

    else:
        for file in os.listdir(folder_path):
            file_path = os.path.join(folder_path, file)
            file_stat = os.stat(file_path)

            if stat.S_ISREG(file_stat.st_mode) and image_util_is_valid_image(file_path):
                image_files.append(file_path)

    return image_files


def image_util_generate_thumbnail(
    image_path: str,
    thumbnail_path: str,
    size: Tuple[int, int] = (600, 600),
) -> bool:
    """Generate a thumbnail, skipping corrupt images and propagating I/O errors."""
    # Opening the source separately ensures filesystem errors propagate.
    with open(image_path, "rb") as source:
        try:
            with Image.open(source) as img:
                img.load()
                thumbnail = img.copy()

        except Exception as error:
            if isinstance(error, OSError) and error.errno is not None:
                raise

            logger.warning(
                "Skipping unreadable image %s: %s",
                image_path,
                error,
            )
            return False

    thumbnail.thumbnail(size)

    if thumbnail.mode not in ("RGB", "L"):
        thumbnail = thumbnail.convert("RGB")

    # Do not catch write errors: a failed thumbnail write means the folder
    # preparation is incomplete and must not be marked safe for cleanup.
    thumbnail.save(thumbnail_path, "JPEG")

    return True


def image_util_remove_files(
    file_paths: Iterable[Optional[str]],
) -> List[str]:
    """Delete files and return paths that could not be deleted."""
    failed = []

    for file_path in file_paths:
        if not file_path:
            continue

        try:
            os.remove(file_path)
            logger.info("Removed file: %s", file_path)

        except FileNotFoundError:
            pass

        except OSError as error:
            logger.error(
                "Error removing file %s: %s",
                file_path,
                error,
            )
            failed.append(file_path)

    return failed


def image_util_remove_obsolete_images(
    folder_id_list: List[FolderId],
    folder_paths_by_id: Optional[Dict[FolderId, str]] = None,
) -> int:
    """
    Remove obsolete image records only when storage availability is verifiable.

    Missing files are not deleted from the database because an unmounted
    external volume can leave its mount-point directory accessible. Without a
    persisted storage identity, this function cannot safely distinguish an
    actually deleted file from an unavailable volume, so it aborts cleanup.
    Permission and other filesystem errors also abort cleanup.
    """
    folder_paths_by_id = folder_paths_by_id or {}
    existing_db_images = db_get_images_by_folder_ids(folder_id_list)

    obsolete_images = []
    obsolete_thumbnails = []

    for image_id, image_path, thumbnail_path in existing_db_images:
        folder_id = None

        # Find the registered root folder for this image.
        for candidate_folder_id, folder_path in folder_paths_by_id.items():
            try:
                common_path = os.path.commonpath(
                    [
                        os.path.abspath(image_path),
                        os.path.abspath(folder_path),
                    ]
                )
            except ValueError:
                continue

            if common_path == os.path.abspath(folder_path):
                folder_id = candidate_folder_id
                break

        if folder_id is None:
            logger.warning(
                "Cannot determine registered folder for image %s; "
                "skipping obsolete-image cleanup",
                image_path,
            )
            return 0

        registered_folder = folder_paths_by_id[folder_id]

        try:
            os.stat(registered_folder)
        except OSError as error:
            logger.error(
                "Cannot verify registered folder %s; aborting cleanup: %s",
                registered_folder,
                error,
            )
            return 0

        try:
            os.stat(image_path)

        except FileNotFoundError:
            # The file may be genuinely deleted, or its external volume may
            # have been unmounted while the mount-point directory remains.
            # os.stat() on the mount point cannot distinguish those cases.
            # Until a persistent device identity is stored and verified,
            # preserve every database record and abort this cleanup pass.
            logger.warning(
                "Image %s is missing; aborting obsolete-image cleanup because "
                "the original storage device cannot be verified",
                image_path,
            )
            return 0

        except OSError as error:
            logger.error(
                "Cannot verify image %s; aborting cleanup: %s",
                image_path,
                error,
            )
            return 0

    if obsolete_images:
        image_util_remove_files(obsolete_thumbnails)

        delete_success = db_delete_images_by_ids(obsolete_images)

        if not delete_success:
            logger.error("Failed to delete obsolete image records from database")
            return 0

        logger.info(
            "Removed %s obsolete image(s) from database",
            len(obsolete_images),
        )

    return len(obsolete_images)


def image_util_delete_images(
    image_ids: List[str],
    delete_from_device: bool = False,
) -> Dict[str, List[str]]:
    """Delete images from the gallery, optionally deleting files from disk."""
    image_ids = list(dict.fromkeys(image_ids))
    images = db_get_images_by_ids(image_ids)

    if not images:
        return {
            "deleted_ids": [],
            "failed_paths": [],
        }

    failed_paths = []
    deletable = []
    deleted_ids = []

    if delete_from_device:
        for image in images:
            failed = image_util_remove_files([image["path"]])

            if failed:
                failed_paths.extend(failed)
            else:
                deletable.append(image)

        candidate_ids = [image["id"] for image in deletable]

        if candidate_ids:
            if db_delete_images_by_ids(candidate_ids):
                deleted_ids = candidate_ids
            else:
                failed_paths.extend(image["path"] for image in deletable)
                deletable = []

    else:
        deletable = list(images)

        entries = [
            (
                image["path"],
                image.get("folder_id") or None,
            )
            for image in deletable
        ]

        exclude_and_delete_result = db_exclude_and_delete_images(
            entries,
            [image["id"] for image in deletable],
        )

        if exclude_and_delete_result is None:
            failed_paths.extend(image["path"] for image in deletable)
            deletable = []

        else:
            deleted_ids = exclude_and_delete_result
            deleted = set(deleted_ids)

            deletable = [image for image in deletable if image["id"] in deleted]

    image_util_remove_files([image.get("thumbnailPath") for image in deletable])

    return {
        "deleted_ids": deleted_ids,
        "failed_paths": failed_paths,
    }


def image_util_create_folder_path_mapping(
    folder_ids: List[Tuple[FolderId, str]],
) -> Dict[str, FolderId]:
    """Create a mapping from absolute folder paths to folder IDs."""
    folder_path_to_id = {}

    for folder_id, folder_path in folder_ids:
        path = os.path.abspath(folder_path)
        folder_path_to_id[path] = folder_id

    return folder_path_to_id


def image_util_find_folder_id_for_image(
    image_path: str,
    folder_path_to_id: Dict[str, FolderId],
) -> Optional[FolderId]:
    """Find the most specific registered folder ID for an image path."""
    parent_folder = os.path.dirname(os.path.abspath(image_path))
    current_path = parent_folder

    while current_path:
        if current_path in folder_path_to_id:
            return folder_path_to_id[current_path]

        parent = os.path.dirname(current_path)

        if parent == current_path:
            break

        current_path = parent

    return None


def image_util_is_valid_image(file_path: str) -> bool:
    """Check whether a file is a valid image with an allowed extension."""
    if Path(file_path).suffix.lower() not in SUPPORTED_IMAGE_EXTENSIONS:
        return False

    # Filesystem errors from open() propagate to the folder scan.
    with open(file_path, "rb") as source:
        try:
            with Image.open(source) as img:
                img.verify()

            return True

        except Exception as error:
            # Pillow can raise OSError for corrupt image bytes too. Those
            # decoder errors commonly have no errno; actual filesystem errors
            # with an errno must propagate.
            if isinstance(error, OSError) and error.errno is not None:
                raise

            logger.debug(
                "Skipping invalid image %s: %s",
                file_path,
                error,
            )
            return False


def _convert_to_degrees(value):
    """Convert a GPS coordinate from degrees, minutes, seconds to degrees."""

    def to_float(item):
        if hasattr(item, "numerator") and hasattr(item, "denominator"):
            denominator = float(item.denominator)

            if denominator == 0.0:
                raise ZeroDivisionError("EXIF GPS rational denominator is zero")

            return float(item.numerator) / denominator

        return float(item)

    degrees, minutes, seconds = (to_float(item) for item in value[:3])

    return degrees + (minutes / 60.0) + (seconds / 3600.0)


def _extract_gps_coordinates(
    exif_data: Any,
) -> Tuple[float | None, float | None]:
    """Extract GPS latitude and longitude from EXIF data."""
    latitude = None
    longitude = None

    if not exif_data:
        return latitude, longitude

    gps_data = exif_data.get_ifd(GPS_INFO_TAG)

    if not isinstance(gps_data, dict):
        return latitude, longitude

    try:
        lat_dms = gps_data.get(2)
        lat_ref = gps_data.get(1)
        lon_dms = gps_data.get(4)
        lon_ref = gps_data.get(3)

        if not (lat_dms and lat_ref and lon_dms and lon_ref):
            return latitude, longitude

        if isinstance(lat_ref, bytes):
            lat_ref = lat_ref.decode("ascii")

        if isinstance(lon_ref, bytes):
            lon_ref = lon_ref.decode("ascii")

        latitude = _convert_to_degrees(lat_dms)

        if lat_ref.strip() != "N":
            latitude = -latitude

        longitude = _convert_to_degrees(lon_dms)

        if lon_ref.strip() != "E":
            longitude = -longitude

    except (
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        AttributeError,
        ZeroDivisionError,
    ):
        latitude = None
        longitude = None

    return latitude, longitude


def _extract_capture_datetime(
    exif_data: Any,
) -> Optional[str]:
    """Extract the capture timestamp from EXIF data."""
    if exif_data is None:
        return None

    tag_ids = {
        name: tag_id
        for tag_id, name in ExifTags.TAGS.items()
        if name in CAPTURE_DATE_TAGS
    }

    sources = []

    try:
        sources.append(exif_data.get_ifd(EXIF_IFD_POINTER) or {})
    except (AttributeError, KeyError, OSError, ValueError):
        pass

    try:
        sources.append(dict(exif_data))
    except (TypeError, ValueError):
        pass

    for name in CAPTURE_DATE_TAGS:
        tag_id = tag_ids.get(name)

        if tag_id is None:
            continue

        for source in sources:
            value = source.get(tag_id)

            if not value:
                continue

            if isinstance(value, (bytes, bytearray)):
                value = value.decode("utf-8", "ignore")

            value = str(value).strip().split("\x00", 1)[0]

            if value:
                return value

    return None


def image_util_extract_metadata(image_path: str) -> dict:
    """Extract image metadata while handling missing and corrupt files safely."""
    logger.debug("image_util_extract_metadata called for: %s", image_path)

    def unknown_metadata():
        return {
            "name": os.path.basename(image_path),
            "date_created": None,
            "date_source": DATE_SOURCE_UNKNOWN,
            "width": 0,
            "height": 0,
            "file_location": image_path,
            "file_size": 0,
            "file_mtime": 0,
            "item_type": "unknown",
        }

    # A genuinely missing file is not a filesystem scan failure.
    try:
        stats = os.stat(image_path)
    except FileNotFoundError:
        return unknown_metadata()
    # Permission and other filesystem errors must propagate.
    except OSError:
        raise

    date_source = DATE_SOURCE_EXIF

    try:
        with Image.open(image_path) as img:
            width, height = img.size
            mime_type = Image.MIME.get(img.format, "unknown")

            try:
                exif_data = (
                    img.getexif()
                    if hasattr(img, "getexif")
                    else getattr(img, "_getexif", lambda: None)()
                )
            except Exception:
                exif_data = None

            dt_original = _extract_capture_datetime(exif_data)
            if dt_original:
                try:
                    datetime.datetime.strptime(dt_original, "%Y:%m:%d %H:%M:%S")
                except ValueError:
                    dt_original = None

            latitude, longitude = _extract_gps_coordinates(exif_data)

            if not dt_original or latitude is None:
                sidecar_dt, sidecar_lat, sidecar_lon = takeout_sidecar_read(image_path)

                if not dt_original and sidecar_dt:
                    dt_original = sidecar_dt
                    date_source = DATE_SOURCE_SIDECAR

                if latitude is None and sidecar_lat is not None:
                    latitude, longitude = sidecar_lat, sidecar_lon

            if dt_original:
                try:
                    date_created = datetime.datetime.strptime(
                        dt_original.strip().split("\x00", 1)[0],
                        "%Y:%m:%d %H:%M:%S",
                    ).isoformat()
                except ValueError:
                    date_created = datetime.datetime.fromtimestamp(
                        stats.st_mtime
                    ).isoformat()
                    date_source = DATE_SOURCE_FILESYSTEM
            else:
                date_created = datetime.datetime.fromtimestamp(
                    stats.st_mtime
                ).isoformat()
                date_source = DATE_SOURCE_FILESYSTEM

    except FileNotFoundError:
        # The file may have disappeared after the initial stat.
        return unknown_metadata()
    except PermissionError:
        raise
    except OSError as error:
        # Pillow uses OSError for corrupt image contents too.
        # Filesystem errors with an errno must not be hidden.
        if error.errno is not None:
            raise

        logger.warning(
            "Unable to decode image metadata for %s: %s",
            image_path,
            error,
        )
        return {
            "name": os.path.basename(image_path),
            "date_created": datetime.datetime.fromtimestamp(stats.st_mtime).isoformat(),
            "date_source": DATE_SOURCE_FILESYSTEM,
            "file_location": image_path,
            "file_size": stats.st_size,
            "file_mtime": int(stats.st_mtime),
            "width": 0,
            "height": 0,
            "item_type": "unknown",
        }
    except Exception as error:
        logger.warning(
            "Unable to extract image metadata for %s: %s",
            image_path,
            error,
        )
        return {
            "name": os.path.basename(image_path),
            "date_created": datetime.datetime.fromtimestamp(stats.st_mtime).isoformat(),
            "date_source": DATE_SOURCE_FILESYSTEM,
            "file_location": image_path,
            "file_size": stats.st_size,
            "file_mtime": int(stats.st_mtime),
            "width": 0,
            "height": 0,
            "item_type": "unknown",
        }

    metadata_dict = {
        "name": os.path.basename(image_path),
        "date_created": date_created,
        "date_source": date_source,
        "width": width,
        "height": height,
        "file_location": image_path,
        "file_size": stats.st_size,
        "file_mtime": int(stats.st_mtime),
        "item_type": mime_type,
    }

    if latitude is not None and longitude is not None:
        metadata_dict["latitude"] = latitude
        metadata_dict["longitude"] = longitude

    return metadata_dict


def image_util_parse_metadata(
    db_metadata: Any,
) -> Mapping[str, Any]:
    """Safely parse image metadata from a database value."""
    if not db_metadata:
        return {}

    if isinstance(db_metadata, str):
        try:
            parsed = json.loads(db_metadata)

            return parsed if isinstance(parsed, dict) else {}

        except (json.JSONDecodeError, TypeError):
            return {}

    if isinstance(db_metadata, dict):
        return db_metadata

    return {}
