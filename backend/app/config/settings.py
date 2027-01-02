from __future__ import annotations

import logging
import os
import sys
from platformdirs import user_data_dir, user_pictures_dir

logger = logging.getLogger(__name__)


if getattr(sys, "frozen", False):
    MODEL_EXPORTS_PATH = os.path.join(user_data_dir("PictoPy"), "models")
else:
    MODEL_EXPORTS_PATH = os.path.normpath(
        os.path.join(os.path.dirname(__file__), "..", "models", "ONNX_Exports")
    )

# Microservice URLs
SYNC_MICROSERVICE_URL = "http://localhost:52124"

# The album share listener. Unlike the backend and sync service it binds 0.0.0.0,
# so anything that can route to this machine can reach it.
SHARE_SERVER_PORT = 52125

# Receives photos from a phone. Also binds 0.0.0.0, over plain HTTP. Far enough
# from the share port that neither can land on the other when it is busy.
RECEIVE_SERVER_PORT = 52130

CONFIDENCE_PERCENT = 0.6
# Object Detection Models:
SMALL_OBJ_DETECTION_MODEL = f"{MODEL_EXPORTS_PATH}/YOLOv11_Small.onnx"
NANO_OBJ_DETECTION_MODEL = f"{MODEL_EXPORTS_PATH}/YOLOv11_Nano.onnx"
MEDIUM_OBJ_DETECTION_MODEL = f"{MODEL_EXPORTS_PATH}/YOLOv11_Medium.onnx"

# Face Detection Models:
SMALL_FACE_DETECTION_MODEL = f"{MODEL_EXPORTS_PATH}/YOLOv11_Small_Face.onnx"
NANO_FACE_DETECTION_MODEL = f"{MODEL_EXPORTS_PATH}/YOLOv11_Nano_Face.onnx"
MEDIUM_FACE_DETECTION_MODEL = f"{MODEL_EXPORTS_PATH}/YOLOv11_Medium_Face.onnx"

# FaceNet Model to extract face embeddings:
DEFAULT_FACENET_MODEL = f"{MODEL_EXPORTS_PATH}/FaceNet_128D.onnx"

TEST_INPUT_PATH = "tests/inputs"
TEST_OUTPUT_PATH = "tests/outputs"
if os.getenv("GITHUB_ACTIONS") == "true":
    DATABASE_PATH = os.path.join(os.getcwd(), "test_db.sqlite3")
else:
    DATABASE_PATH = os.path.join(user_data_dir("PictoPy"), "database", "PictoPy.db")
THUMBNAIL_IMAGES_PATH = os.path.join(user_data_dir("PictoPy"), "thumbnails")
VIDEO_FRAMES_PATH = os.path.join(user_data_dir("PictoPy"), "video_frames")


# Whatever is in these folders gets uploaded. Some have a longer name, such as
# "OneDrive - Company", and macOS keeps most of them in CloudStorage.
_CLOUD_FOLDERS = (
    "cloudstorage",
    "dropbox",
    "google drive",
    "icloud",
    "mobile documents",
    "my drive",
    "nextcloud",
    "onedrive",
    "owncloud",
    "pcloud",
)


def _receive_parent(pictures: str) -> str:
    """The pictures folder, or the home folder if a cloud would get a copy."""
    places = [pictures]
    if os.name != "nt":
        # It may be a link to such a folder. Windows knows where it really is,
        # and would wait for a network drive here.
        places.append(os.path.realpath(pictures))
    folders = "/".join(places).replace("\\", "/").lower().split("/")
    if any(folder.startswith(_CLOUD_FOLDERS) for folder in folders):
        return os.path.expanduser("~")
    return pictures


# Files still arriving from a phone. Kept away from any folder the library
# watches, so it cannot import half a photo.
RECEIVE_INCOMING_PATH = os.path.join(user_data_dir("PictoPy"), "receiving")
# Where they go once they are complete.
RECEIVE_FOLDER_PATH = os.path.join(_receive_parent(user_pictures_dir()), "PictoShare")
# The most that fits on a USB stick formatted with FAT32.
RECEIVE_MAX_FILE_BYTES = 4 * 1024**3 - 1
# How much of a file a phone reads, hashes and sends at a time.
RECEIVE_BLOCK_BYTES = 8 * 1024**2
IMAGES_PATH = "./images"


def _get_env_float(
    name: str,
    default: float,
    min_value: float | None = None,
    max_value: float | None = None,
) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning(
            "Invalid value %r for %s (expected float); using default %s",
            raw,
            name,
            default,
        )
        return default
    if (min_value is not None and value < min_value) or (
        max_value is not None and value > max_value
    ):
        logger.warning(
            "Out-of-range value %s for %s (expected [%s, %s]); using default %s",
            value,
            name,
            min_value,
            max_value,
            default,
        )
        return default
    return value


def _get_env_str(name: str, default: str) -> str:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw


def _get_env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    logger.warning(
        "Invalid value %r for %s (expected a boolean); using default %s",
        raw,
        name,
        default,
    )
    return default


# SigLIP2 Configuration
SIGLIP2_ACTIVE_CHECKPOINT = _get_env_str("SIGLIP2_ACTIVE_CHECKPOINT", "base")
SIGLIP2_QUERY_TEMPLATE = _get_env_str(
    "SIGLIP2_QUERY_TEMPLATE", "This is a photo of {query}."
)
SIGLIP2_SCORING_METADATA = {
    "base": {
        "logit_scale": 4.724453449249268,
        "logit_bias": -16.771724700927734,
        "model_version": "siglip2-base-patch16-224",
        "input_resolution": 224,
    },
    "large": {
        "logit_scale": 4.6823530197143555,
        "logit_bias": -16.347614288330078,
        "model_version": "siglip2-large-patch16-384",
        "input_resolution": 384,
    },
    "so400m": {
        "logit_scale": 4.699519157409668,
        "logit_bias": -15.932647705078125,
        "model_version": "siglip2-so400m-patch14-384",
        "input_resolution": 384,
    },
}

if SIGLIP2_ACTIVE_CHECKPOINT not in SIGLIP2_SCORING_METADATA:
    logger.warning(
        "Unknown SIGLIP2_ACTIVE_CHECKPOINT %r (expected one of %s); using default %s",
        SIGLIP2_ACTIVE_CHECKPOINT,
        list(SIGLIP2_SCORING_METADATA.keys()),
        "base",
    )
    SIGLIP2_ACTIVE_CHECKPOINT = "base"


def _get_env_int(
    name: str,
    default: int,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning(
            "Invalid value %r for %s (expected int); using default %s",
            raw,
            name,
            default,
        )
        return default
    if (min_value is not None and value < min_value) or (
        max_value is not None and value > max_value
    ):
        logger.warning(
            "Out-of-range value %s for %s (expected [%s, %s]); using default %s",
            value,
            name,
            min_value,
            max_value,
            default,
        )
        return default
    return value


SIGLIP2_EMBED_BATCH_SIZE = _get_env_int("SIGLIP2_EMBED_BATCH_SIZE", 8, min_value=1)
SIGLIP2_TEXT_MAX_LENGTH = 64
SIGLIP2_TOKENIZER_PAD_ID = 0
SIGLIP2_TOKENIZER_PAD_TOKEN = "<pad>"
# Bare-noun queries score low in absolute terms; 0.02 measurably cut true positives.
SIGLIP2_MATCH_THRESHOLD = _get_env_float("SIGLIP2_MATCH_THRESHOLD", 0.01, min_value=0.0)

# Label vectors score ~100x below live queries, so these floors don't compare to
# SIGLIP2_MATCH_THRESHOLD. Calibration: backend/scripts/vocabulary/calibration_report.json.
SEMANTIC_SCORE_TOP_K = _get_env_int("SEMANTIC_SCORE_TOP_K", 15, min_value=1)
# stricter cut for tag chips / tag lists; stored rows keep the full top-K
SEMANTIC_DISPLAY_TOP_K = _get_env_int("SEMANTIC_DISPLAY_TOP_K", 5, min_value=1)
SEMANTIC_BUCKET_THRESHOLDS = {
    "scene": 5e-05,
    "object": 1e-04,
    "event": 5e-05,
    "attribute": 1e-04,
}
SEMANTIC_DEFAULT_THRESHOLD = 5e-05

# One frame every N seconds, not per frame (30fps = 1800 passes a minute), to bound cost.
# These bounds also back the user-preferences schema, so the API can't accept what the sampler rejects.
VIDEO_FRAME_INTERVAL_MIN = 0.5
VIDEO_FRAME_INTERVAL_MAX = 300.0
VIDEO_FRAME_INTERVAL_SECONDS = _get_env_float(
    "VIDEO_FRAME_INTERVAL_SECONDS",
    5.0,
    min_value=VIDEO_FRAME_INTERVAL_MIN,
    max_value=VIDEO_FRAME_INTERVAL_MAX,
)
VIDEO_MAX_FRAMES_PER_VIDEO = _get_env_int(
    "VIDEO_MAX_FRAMES_PER_VIDEO", 200, min_value=1
)
# Frames are saved above SigLIP2's largest input (384) so a checkpoint swap
# doesn't require re-extraction, and large enough for faces to clear
# PICTO_CLUSTERING_MIN_FACE_SIZE: at 640px, 82% of detected faces fell below it.
VIDEO_FRAME_MAX_DIMENSION = _get_env_int(
    "VIDEO_FRAME_MAX_DIMENSION", 1280, min_value=64
)
# A tag must appear in this many frames to describe the video; drops one-off
# detections from a single unlucky keyframe.
VIDEO_TAG_MIN_FRAME_SUPPORT = _get_env_int(
    "VIDEO_TAG_MIN_FRAME_SUPPORT", 2, min_value=1
)
VIDEO_TAG_TOP_K = _get_env_int("VIDEO_TAG_TOP_K", 15, min_value=1)
# Off by default: keyframe faces are sound, but a full DBSCAN recluster chains
# through them -- on a real library it fused 7 people's photo clusters into one.
VIDEO_FACE_DETECTION = _get_env_bool("VIDEO_FACE_DETECTION", False)
# Keyframes seconds apart rarely repeat a pose, so the dedupe is loose insurance
# against near-identical frames; the per-video cap is what bounds crowd videos.
VIDEO_FACE_DEDUPE_THRESHOLD = _get_env_float(
    "VIDEO_FACE_DEDUPE_THRESHOLD", 0.92, min_value=0.0, max_value=1.0
)
VIDEO_MAX_FACES_PER_VIDEO = _get_env_int("VIDEO_MAX_FACES_PER_VIDEO", 40, min_value=1)

# Clustering Configuration
PICTO_CLUSTERING_EPS = _get_env_float("PICTO_CLUSTERING_EPS", 0.75, min_value=0.0)
PICTO_CLUSTERING_MIN_SAMPLES = _get_env_int(
    "PICTO_CLUSTERING_MIN_SAMPLES", 2, min_value=1
)
if PICTO_CLUSTERING_MIN_SAMPLES < 2:
    logger.warning(
        f"PICTO_CLUSTERING_MIN_SAMPLES={PICTO_CLUSTERING_MIN_SAMPLES} is invalid "
        f"(minimum is 2). Resetting to 2 to prevent cluster chaining."
    )
    PICTO_CLUSTERING_MIN_SAMPLES = 2
PICTO_CLUSTERING_SIMILARITY_THRESHOLD = _get_env_float(
    "PICTO_CLUSTERING_SIMILARITY_THRESHOLD", 0.65, min_value=0.0, max_value=1.0
)
PICTO_CLUSTERING_MERGE_THRESHOLD = _get_env_float(
    "PICTO_CLUSTERING_MERGE_THRESHOLD", 0.7, min_value=0.0, max_value=1.0
)
PICTO_CLUSTERING_CONF_THRESHOLD = _get_env_float(
    "PICTO_CLUSTERING_CONF_THRESHOLD", 0.45, min_value=0.0, max_value=1.0
)
# Laplacian variance is low (~40-75) on clean studio portraits, so keep this permissive.
PICTO_CLUSTERING_BLUR_THRESHOLD = _get_env_float(
    "PICTO_CLUSTERING_BLUR_THRESHOLD", 20.0, min_value=0.0
)
PICTO_CLUSTERING_MIN_FACE_SIZE = _get_env_int(
    "PICTO_CLUSTERING_MIN_FACE_SIZE", 1000, min_value=1
)


# Separate pool for folder indexing so it never queues behind AI tagging.
INDEXING_MAX_WORKERS = _get_env_int("INDEXING_MAX_WORKERS", 2, min_value=1, max_value=8)
# Supported media formats. Single source of truth for backend validation
# (image_util_is_valid_image) and the /config/supported-extensions endpoint
# consumed by the Tauri frontend's "Open Original File" command.
SUPPORTED_IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".bmp",
    ".tiff",
    ".tif",
    ".gif",
}
SUPPORTED_VIDEO_EXTENSIONS = {
    ".mp4",
    ".mov",
    ".webm",
    ".m4v",
}
