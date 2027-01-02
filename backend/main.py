"""
This module contains the main FastAPI application.
"""

import multiprocessing
import os
import json
import asyncio

from app.config.settings import (
    DATABASE_PATH,
    THUMBNAIL_IMAGES_PATH,
    INDEXING_MAX_WORKERS,
)
from uvicorn import Config, Server
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from concurrent.futures import ProcessPoolExecutor
from app.database.faces import db_create_faces_table, db_repair_orphaned_faces
from app.database.images import db_create_images_table
from app.database.videos import db_create_videos_table
from app.database.face_clusters import db_create_clusters_table
from app.database.yolo_mapping import db_create_YOLO_classes_table
from app.database.albums import db_create_albums_table
from app.database.albums import db_create_album_images_table
from app.database.folders import (
    db_create_folders_table,
    db_clear_stale_processing_flags,
)
from app.database.metadata import db_create_metadata_table
from app.database.semantic_labels import db_create_semantic_labels_table
from app.database.image_embeddings import db_create_image_embeddings_table
from app.database.video_frames import db_create_video_frames_tables
from app.database.memories import db_create_memories_table
from app.database.xmp_export_state import db_create_image_xmp_state_table
from app.utils.semantic_labels import (
    semantic_util_sync_vocabulary,
    semantic_util_build_label_embeddings,
    semantic_util_score_images,
    semantic_util_score_videos,
)

from app.routes.folders import router as folders_router
from app.routes.albums import router as albums_router
from app.routes.images import router as images_router
from app.routes.videos import router as videos_router
from app.routes.face_clusters import (
    router as face_clusters_router,
    _cleanup_stale_recluster_tasks,
)
from app.routes.user_preferences import router as user_preferences_router
from app.routes.memories import router as memories_router
from app.routes.shutdown import router as shutdown_router
from app.routes.receive import router as receive_router
from app.routes.share import router as share_router
from app.routes.models import router as models_router, _cleanup_stale_tasks
from app.routes.config import router as config_router
from app.routes.metadata_export import router as metadata_export_router
from app.utils.xmp.debounce import ExportDebouncer
from app.utils.xmp.exporter import xmp_export_if_enabled
from app.receive.cleanup import receive_cleanup_leftovers
from app.utils.receive import receive_util_close
from app.share.server import share_server_stop
from fastapi.openapi.utils import get_openapi
from app.logging.setup_logging import (
    configure_uvicorn_logging,
    setup_logging,
    get_logger,
)

# Set up standard logging first
setup_logging("backend")

# Configure Uvicorn logging to use our custom formatter
configure_uvicorn_logging("backend")

path = os.path.dirname(DATABASE_PATH)
os.makedirs(path, exist_ok=True)

os.makedirs(THUMBNAIL_IMAGES_PATH, exist_ok=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create tables and initialize systems
    generate_openapi_json()
    # If PictoPy was killed during a transfer, half a photo may still be here.
    receive_cleanup_leftovers()
    db_create_folders_table()
    db_create_images_table()
    db_create_videos_table()
    db_create_semantic_labels_table()
    db_create_image_embeddings_table()
    db_create_video_frames_tables()
    db_create_YOLO_classes_table()
    db_create_clusters_table()  # Create clusters table first since faces references it
    db_create_faces_table()
    db_create_albums_table()
    db_create_album_images_table()
    db_create_metadata_table()
    db_create_memories_table()  # References images(id) and videos(id)
    # Last: its triggers watch most of the tables above.
    db_create_image_xmp_state_table()
    # Nothing is indexing or tagging yet, so anything still flagged busy is
    # left over from a previous session and would block memory generation.
    db_clear_stale_processing_flags()
    # Faces written before FKs were enforced can point at deleted images,
    # keyframes or clusters; they would otherwise keep feeding clustering.
    db_repair_orphaned_faces()
    # Needs the mappings table (created above): semantic labels register
    # there as class_ids >= SEMANTIC_CLASS_ID_OFFSET
    semantic_util_sync_vocabulary()
    # Its own pool, so folder indexing never queues behind AI tagging.
    app.state.indexing_executor = ProcessPoolExecutor(max_workers=INDEXING_MAX_WORKERS)
    app.state.executor = ProcessPoolExecutor(max_workers=1)
    # Self-gating no-ops unless something is missing/stale (fresh install,
    # checkpoint swap, edited seed). Single-worker executor runs them in
    # order: the scoring sweep needs the label embeddings.
    app.state.executor.submit(semantic_util_build_label_embeddings)
    app.state.executor.submit(semantic_util_score_images)
    app.state.executor.submit(semantic_util_score_videos)
    # Anything left pending last session (failed writes, edits just before
    # quitting) is written now; a no-op while the Settings toggle is off.
    app.state.executor.submit(xmp_export_if_enabled)
    # Edits from the routes fold into one pass a few seconds after the last.
    app.state.metadata_export_debouncer = ExportDebouncer(
        lambda: app.state.executor.submit(xmp_export_if_enabled)
    )

    # Start the SSE model download cleanup task
    cleanup_task = asyncio.create_task(_cleanup_stale_tasks())
    recluster_cleanup_task = asyncio.create_task(_cleanup_stale_recluster_tasks())

    try:
        yield
    finally:
        # Before anything that waits for running work: a phone must not keep
        # uploading while the backend finishes indexing.
        await receive_util_close()
        cleanup_task.cancel()
        recluster_cleanup_task.cancel()
        await asyncio.gather(
            cleanup_task, recluster_cleanup_task, return_exceptions=True
        )
        app.state.metadata_export_debouncer.close()
        app.state.indexing_executor.shutdown(wait=True)
        # Closes the only socket bound outside localhost; the in-memory share
        # registry goes with the process.
        await share_server_stop()
        app.state.executor.shutdown(wait=True)


# Create FastAPI app
app = FastAPI(
    lifespan=lifespan,
    title="PictoPy",
    description="The API calls to PictoPy are done via HTTP requests. This backend is built using FastAPI.",
    contact={
        "name": "PictoPy Postman Collection",
        "url": "https://www.postman.com/aossie-pictopy/pictopy/overview",
    },
    servers=[
        {"url": "http://localhost:52123", "description": "Local Development server"}
    ],
)


# Initialize logger for this module
logger = get_logger(__name__)


def generate_openapi_json():
    try:
        openapi_schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
            tags=app.openapi_tags,
            servers=app.servers,
        )
        openapi_schema["info"]["contact"] = app.contact

        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        openapi_path = os.path.join(
            project_root, "docs", "backend", "backend_python", "openapi.json"
        )

        os.makedirs(os.path.dirname(openapi_path), exist_ok=True)

        with open(openapi_path, "w") as f:
            json.dump(openapi_schema, f, indent=2)
        logger.info(f"OpenAPI JSON generated at {openapi_path}")
    except Exception as e:
        logger.error(f"Failed to generate openapi.json: {e}")


# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allows all origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Basic health check endpoint
@app.get("/health", tags=["Health"])
async def root():
    return {"message": "PictoPy Server is up and running!"}


app.include_router(folders_router, prefix="/folders", tags=["Folders"])
app.include_router(albums_router, prefix="/albums", tags=["Albums"])
app.include_router(images_router, prefix="/images", tags=["Images"])
app.include_router(videos_router, prefix="/videos", tags=["Videos"])
app.include_router(
    face_clusters_router, prefix="/face-clusters", tags=["Face Clusters"]
)
app.include_router(
    user_preferences_router, prefix="/user-preferences", tags=["User Preferences"]
)
app.include_router(memories_router, prefix="/memories", tags=["Memories"])
app.include_router(shutdown_router, tags=["Shutdown"])
app.include_router(share_router, prefix="/share", tags=["Share"])
app.include_router(receive_router, prefix="/receive", tags=["Receive"])
app.include_router(models_router, prefix="/models", tags=["Models"])
app.include_router(config_router, prefix="/config", tags=["Config"])
app.include_router(
    metadata_export_router, prefix="/metadata-export", tags=["Metadata Export"]
)


# Entry point for running with: python3 main.py
if __name__ == "__main__":
    multiprocessing.freeze_support()  # Required for Windows
    logger = get_logger(__name__)
    logger.info("Starting PictoPy backend server...")

    config = Config(
        app=app,
        host="localhost",
        port=52123,
        log_level="info",
        log_config=None,  # Uvicorn's default config would replace ours
    )
    server = Server(config)
    server.run()
