import asyncio
import logging
from binascii import Error as Base64Error
import base64
from concurrent.futures import CancelledError, Future, ProcessPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Annotated, Dict, Iterator, Optional
import uuid
import os
from fastapi import APIRouter, Depends, HTTPException, Query, status
from app.database.face_clusters import (
    db_get_cluster_by_id,
    db_update_cluster,
    db_get_all_clusters_with_face_counts,
    db_get_images_by_cluster_id,
    db_get_images_by_face_clusters,
    db_get_video_ids_by_cluster_id,
    db_get_video_matches_by_face_clusters,
)
from app.database.videos import db_get_videos_by_ids
from app.utils.videos import video_util_to_video_data
from starlette.datastructures import State

from app.routes.dependencies import get_state, request_metadata_export
from app.utils.background_tasks import background_task_util_reap_forever
from app.utils.face_clusters import cluster_util_face_clusters_sync
from app.schemas.face_clusters import (
    RenameClusterRequest,
    RenameClusterResponse,
    RenameClusterData,
    ErrorResponse,
    GetClustersResponse,
    GetClustersData,
    GlobalReclusterStartData,
    GlobalReclusterStartResponse,
    GlobalReclusterStatusData,
    GlobalReclusterStatusResponse,
    ClusterMetadata,
    GetClusterImagesResponse,
    GetClusterImagesData,
    ImageInCluster,
    MultiPersonSearchRequest,
    MultiPersonSearchResponse,
    MultiPersonSearchData,
    MultiPersonSearchImage,
    MultiPersonSearchVideo,
)
from app.schemas.images import FaceSearchRequest, InputType
from app.utils.faceSearch import (
    DetectFacesResponse,
    GetAllImagesResponse,
    InvalidFaceSelection,
    detect_faces_for_preview,
    perform_face_search,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _log_rescore_outcome(cluster_id: str, done: "Future[int]") -> None:
    """
    Report a rescore that died in the worker.

    A submitted job's exception surfaces only through its Future, so without
    this a failed rescore is silent. The rename itself already stands.
    """
    try:
        done.result()
    except CancelledError:
        logger.info(f"Memory rescore for cluster {cluster_id} was cancelled")
    except Exception:
        logger.error(f"Memory rescore for cluster {cluster_id} failed", exc_info=True)


def _rescore_memories_for_cluster(app_state: State, cluster_id: str) -> None:
    """
    Queue a rescore of memories containing this cluster.

    Offloaded to the shared executor and swallowed on failure: renaming a
    person must succeed whether or not memories can be refreshed.
    """
    try:
        from app.utils.memory_curator import memory_curator_rescore_for_cluster

        executor: ProcessPoolExecutor = app_state.executor
        future = executor.submit(memory_curator_rescore_for_cluster, cluster_id)
        future.add_done_callback(lambda done: _log_rescore_outcome(cluster_id, done))
    except Exception as e:
        logger.error(f"Failed to queue memory rescore for cluster {cluster_id}: {e}")


# Reclustering scans every face embedding and can run past any HTTP timeout
# on large libraries, so it runs as a background task the client polls.
@dataclass
class ReclusterTask:
    status: str = "running"  # running | complete | error
    clusters_created: Optional[int] = None
    faces_skipped: Optional[int] = None
    message: Optional[str] = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: Optional[datetime] = None
    task: Optional[asyncio.Task] = None


recluster_tasks: Dict[str, ReclusterTask] = {}

# Holds the in-flight job's task_id (None when idle). A full recluster rebuilds
# every cluster, so a second concurrent run would race on the same tables.
_active_recluster_task_id: Optional[str] = None

# Minutes a finished job's result stays available for polling, counted from
# completion (not start) so a long job isn't reaped right after it finishes.
RECLUSTER_TASK_TTL_MINUTES = 15


async def _run_global_recluster(task_id: str, app_state: State) -> None:
    global _active_recluster_task_id
    entry = recluster_tasks[task_id]
    try:
        result, total_faces_skipped = await asyncio.to_thread(
            cluster_util_face_clusters_sync, force_full_reclustering=True
        )
        request_metadata_export(app_state)

        entry.status = "complete"
        entry.clusters_created = result or 0
        entry.faces_skipped = total_faces_skipped
        entry.message = (
            "No faces found to cluster"
            if not result
            else "Global reclustering completed successfully."
        )
        logger.info("Global reclustering completed successfully (task_id=%s)", task_id)
    except Exception as e:
        logger.error(f"Global reclustering failed: {str(e)}")
        entry.status = "error"
        entry.message = f"Global reclustering failed: {str(e)}"
    finally:
        # Stamp completion time (cleanup ages results from this) and release
        # the concurrency guard; the result itself stays for the client to poll.
        entry.finished_at = datetime.now(timezone.utc)
        if _active_recluster_task_id == task_id:
            _active_recluster_task_id = None


def _recluster_result_expired(entry: ReclusterTask, now: datetime) -> bool:
    # Running tasks stay: one can legitimately run long, and the guard caps them at one.
    return (
        entry.status != "running"
        and entry.finished_at is not None
        and (now - entry.finished_at).total_seconds() > RECLUSTER_TASK_TTL_MINUTES * 60
    )


async def _cleanup_stale_recluster_tasks() -> None:
    await background_task_util_reap_forever(recluster_tasks, _recluster_result_expired)


@router.put(
    "/{cluster_id}",
    response_model=RenameClusterResponse,
    responses={code: {"model": ErrorResponse} for code in [400, 404, 500]},
)
def rename_cluster(
    cluster_id: str,
    request: RenameClusterRequest,
    app_state: State = Depends(get_state),
):
    """Rename a face cluster by its ID."""
    try:
        # Step 1: Data Validation
        if not cluster_id.strip():
            raise ValueError("Cluster ID cannot be empty")

        if not request.cluster_name.strip():
            raise ValueError("Cluster name cannot be empty")

        # Step 2: Check if cluster exists
        existing_cluster = db_get_cluster_by_id(cluster_id)
        if not existing_cluster:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=ErrorResponse(
                    success=False,
                    error="Cluster Not Found",
                    message=f"Cluster with ID '{cluster_id}' does not exist.",
                ).model_dump(),
            )

        # Step 3: Update cluster name
        updated = db_update_cluster(
            cluster_id=cluster_id,
            cluster_name=request.cluster_name.strip(),
        )

        if not updated:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=ErrorResponse(
                    success=False,
                    error="Update Failed",
                    message=f"Failed to update cluster '{cluster_id}'.",
                ).model_dump(),
            )

        # Naming a person raises the known_people signal for every photo they
        # appear in, so memories already holding those photos are now ranked
        # on stale inputs.
        _rescore_memories_for_cluster(app_state, cluster_id)
        # The name is written into every photo of this person.
        request_metadata_export(app_state)

        return RenameClusterResponse(
            success=True,
            message=f"Successfully renamed cluster to '{request.cluster_name}'",
            data=RenameClusterData(
                cluster_id=cluster_id,
                cluster_name=request.cluster_name.strip(),
            ),
        )

    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=ErrorResponse(
                success=False,
                error="Validation Error",
                message=str(e),
            ).model_dump(),
        )
    except HTTPException as e:
        # Re-raise HTTPExceptions to preserve the status code and detail
        raise e
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=ErrorResponse(
                success=False,
                error="Internal server error",
                message=f"Unable to rename cluster: {str(e)}",
            ).model_dump(),
        )


@router.get(
    "/",
    response_model=GetClustersResponse,
    responses={code: {"model": ErrorResponse} for code in [500]},
)
def get_all_clusters():
    """Get metadata for all face clusters including face counts."""
    try:
        clusters_data = db_get_all_clusters_with_face_counts()

        clusters = [
            ClusterMetadata(
                cluster_id=cluster["cluster_id"],
                cluster_name=cluster["cluster_name"],
                face_count=cluster["face_count"],
                video_count=cluster["video_count"],
                face_image_base64=cluster["face_image_base64"],
            )
            for cluster in clusters_data
        ]

        return GetClustersResponse(
            success=True,
            message=f"Successfully retrieved {len(clusters)} cluster(s)",
            data=GetClustersData(clusters=clusters),
        )

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=ErrorResponse(
                success=False,
                error="Internal server error",
                message=f"Unable to retrieve clusters: {str(e)}",
            ).model_dump(),
        )


@router.get(
    "/{cluster_id}/images",
    response_model=GetClusterImagesResponse,
    responses={code: {"model": ErrorResponse} for code in [404, 500]},
)
def get_cluster_images(cluster_id: str):
    """Get all images that contain faces belonging to a specific cluster."""
    try:
        # Step 1: Validate cluster exists
        cluster = db_get_cluster_by_id(cluster_id)
        if not cluster:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=ErrorResponse(
                    success=False,
                    error="Cluster Not Found",
                    message=f"Cluster with ID '{cluster_id}' does not exist.",
                ).model_dump(),
            )

        # Step 2: Get images for this cluster
        images_data = db_get_images_by_cluster_id(cluster_id)

        # Step 3: Convert to response models
        images = [
            ImageInCluster(
                id=img["image_id"],
                path=img["image_path"],
                thumbnailPath=img["thumbnail_path"],
                metadata=img["metadata"],
                face_id=img["face_id"],
                confidence=img["confidence"],
                bbox=img["bbox"],
            )
            for img in images_data
        ]

        # Step 4: Videos this person appears in, shaped like the videos routes
        # return them so the frontend reuses the same card.
        videos = video_util_to_video_data(
            db_get_videos_by_ids(db_get_video_ids_by_cluster_id(cluster_id))
        )

        return GetClusterImagesResponse(
            success=True,
            message=(
                f"Successfully retrieved {len(images)} image(s) and "
                f"{len(videos)} video(s) for cluster '{cluster_id}'"
            ),
            data=GetClusterImagesData(
                cluster_id=cluster_id,
                cluster_name=cluster["cluster_name"],
                images=images,
                total_images=len(images),
                videos=videos,
                total_videos=len(videos),
            ),
        )

    except HTTPException as e:
        # Re-raise HTTPExceptions to preserve the status code and detail
        raise e
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=ErrorResponse(
                success=False,
                error="Internal server error",
                message=f"Unable to retrieve images for cluster: {str(e)}",
            ).model_dump(),
        )


@contextmanager
def _query_image_path(
    payload: FaceSearchRequest, input_type: InputType
) -> Iterator[str]:
    """
    Validate the query photo and yield a local path to it.

    A base64 upload is written to a temp file that is removed on exit, so the
    face-search and detect-faces routes share one copy of this handling.
    """
    if input_type == InputType.path:
        local_file_path = payload.path

        if not local_file_path:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ErrorResponse(
                    success=False,
                    error="No Image path provided ",
                    message="image path is required.",
                ).model_dump(),
            )
        if not os.path.isfile(local_file_path):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ErrorResponse(
                    success=False,
                    error="Invalid file path",
                    message="The provided path is not a valid file",
                ).model_dump(),
            )
        yield local_file_path
        return

    base64_data = payload.base64_data
    if not base64_data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=ErrorResponse(
                success=False,
                error="No base64 data",
                message="Base64 image data is required.",
            ).model_dump(),
        )

    MAX_B64_LEN = 14_000_000  # about 10MB once base64-decoded
    if len(base64_data) > MAX_B64_LEN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=ErrorResponse(
                success=False,
                error="Payload too large",
                message="Base64 image exceeds maximum allowed size.",
            ).model_dump(),
        )
    try:
        image_bytes = base64.b64decode(base64_data.split(",")[-1])
    except (Base64Error, ValueError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=ErrorResponse(
                success=False,
                error="Invalid base64 data",
                message="The provided base64 image data is malformed or invalid.",
            ).model_dump(),
        )

    format_match = (
        base64_data.split(";")[0].split("/")[-1] if ";" in base64_data else "jpeg"
    )
    extension = (
        format_match
        if format_match in ["jpeg", "jpg", "png", "gif", "webp"]
        else "jpeg"
    )
    image_id = str(uuid.uuid4())[:8]
    temp_dir = "temp_uploads"
    os.makedirs(temp_dir, exist_ok=True)
    local_image_path = os.path.join(temp_dir, f"{image_id}.{extension}")

    try:
        with open(local_image_path, "wb") as f:
            f.write(image_bytes)
        yield local_image_path
    finally:
        if os.path.exists(local_image_path):
            os.remove(local_image_path)


@router.post(
    "/detect-faces",
    response_model=DetectFacesResponse,
    responses={code: {"model": ErrorResponse} for code in [400, 500]},
)
def detect_query_faces(
    payload: FaceSearchRequest,
    input_type: Annotated[
        InputType, Query(description="Choose input type: 'path' or 'base64'")
    ] = InputType.path,
) -> DetectFacesResponse:
    """List the faces in a photo, so the caller can choose which to search with."""
    with _query_image_path(payload, input_type) as image_path:
        return detect_faces_for_preview(image_path)


@router.post(
    "/face-search",
    response_model=None,
    responses={code: {"model": ErrorResponse} for code in [400, 500]},
)
def face_tagging(
    payload: FaceSearchRequest,
    input_type: Annotated[
        InputType, Query(description="Choose input type: 'path' or 'base64'")
    ] = InputType.path,
) -> GetAllImagesResponse:
    if payload.face_indices is not None and not payload.face_indices:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=ErrorResponse(
                success=False,
                error="No face selected",
                message="Select at least one face to search with.",
            ).model_dump(),
        )

    with _query_image_path(payload, input_type) as image_path:
        try:
            return perform_face_search(
                image_path,
                payload.face_indices,
                payload.match_mode,
                payload.detection_id,
            )
        except InvalidFaceSelection as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ErrorResponse(
                    success=False,
                    error="Invalid face selection",
                    message=str(e),
                ).model_dump(),
            )


@router.post(
    "/global-recluster",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=GlobalReclusterStartResponse,
    responses={code: {"model": ErrorResponse} for code in [500]},
)
async def trigger_global_reclustering(
    app_state: State = Depends(get_state),
) -> GlobalReclusterStartResponse:
    """
    Start a global face reclustering job in the background.
    This forces full reclustering regardless of the 24-hour rule.

    Returns immediately with a task_id; poll
    GET /face-clusters/global-recluster/{task_id} for the result, since
    reclustering runs over every face embedding and can take a long time
    on large libraries.

    If a reclustering job is already running, its task_id is returned instead
    of starting a second (concurrent runs would race on the cluster tables).
    """
    global _active_recluster_task_id

    if _active_recluster_task_id is not None:
        logger.info(
            "Global reclustering already in progress (task_id=%s); reusing it",
            _active_recluster_task_id,
        )
        return GlobalReclusterStartResponse(
            success=True,
            message="Global reclustering already in progress.",
            data=GlobalReclusterStartData(task_id=_active_recluster_task_id),
        )

    task_id = str(uuid.uuid4())
    entry = ReclusterTask()
    recluster_tasks[task_id] = entry
    _active_recluster_task_id = task_id
    entry.task = asyncio.create_task(_run_global_recluster(task_id, app_state))

    logger.info("Started manual global face reclustering (task_id=%s)", task_id)

    return GlobalReclusterStartResponse(
        success=True,
        message="Global reclustering started.",
        data=GlobalReclusterStartData(task_id=task_id),
    )


@router.get(
    "/global-recluster/{task_id}",
    response_model=GlobalReclusterStatusResponse,
    responses={code: {"model": ErrorResponse} for code in [404, 500]},
)
async def get_global_recluster_status(task_id: str) -> GlobalReclusterStatusResponse:
    """Poll the status of a previously started global reclustering job."""
    entry = recluster_tasks.get(task_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ErrorResponse(
                success=False,
                error="Task Not Found",
                message=f"Recluster task '{task_id}' not found or expired.",
            ).model_dump(),
        )

    if entry.status == "running":
        return GlobalReclusterStatusResponse(
            success=True,
            data=GlobalReclusterStatusData(status="running"),
        )

    # Leave the entry in place so repeated polls (multiple tabs, retries) see
    # the same result; _cleanup_stale_recluster_tasks reaps it once stale.
    if entry.status == "error":
        return GlobalReclusterStatusResponse(
            success=False,
            message=entry.message,
            data=GlobalReclusterStatusData(status="error"),
        )

    return GlobalReclusterStatusResponse(
        success=True,
        message=entry.message,
        data=GlobalReclusterStatusData(
            status="complete",
            clusters_created=entry.clusters_created,
            faces_skipped=entry.faces_skipped,
        ),
    )


@router.post(
    "/multi-search",
    response_model=MultiPersonSearchResponse,
    responses={code: {"model": ErrorResponse} for code in [400, 404, 500]},
)
def search_images_by_multiple_faces(body: MultiPersonSearchRequest):
    """Search for images containing multiple face identities, ranked by match count."""
    try:
        if not body.cluster_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ErrorResponse(
                    success=False,
                    error="Validation Error",
                    message="cluster_ids cannot be empty.",
                ).model_dump(),
            )
        if body.match_mode not in ("match_any", "match_all"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ErrorResponse(
                    success=False,
                    error="Validation Error",
                    message="match_mode must be 'match_any' or 'match_all'.",
                ).model_dump(),
            )

        rows = db_get_images_by_face_clusters(body.cluster_ids, body.match_mode)

        images = [
            MultiPersonSearchImage(
                id=row["image_id"],
                path=row["image_path"],
                thumbnailPath=row["thumbnail_path"],
                metadata=row["metadata"],
                match_count=row["match_count"],
            )
            for row in rows
        ]

        # Same people, in videos. Keyed rather than zipped: db_get_videos_by_ids
        # drops ids it can't find, which would shift counts onto other videos.
        matches = db_get_video_matches_by_face_clusters(
            body.cluster_ids, body.match_mode
        )
        match_counts = dict(matches)
        videos = [
            MultiPersonSearchVideo(
                **video.model_dump(), match_count=match_counts[video.id]
            )
            for video in video_util_to_video_data(
                db_get_videos_by_ids([video_id for video_id, _ in matches])
            )
        ]

        return MultiPersonSearchResponse(
            success=True,
            message=(
                f"Found {len(images)} image(s) and {len(videos)} video(s) "
                "matching the selected people."
            ),
            data=MultiPersonSearchData(
                images=images,
                total=len(images),
                match_mode=body.match_mode,
                videos=videos,
                total_videos=len(videos),
            ),
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=ErrorResponse(
                success=False,
                error="Internal server error",
                message=f"Multi-person search failed: {str(e)}",
            ).model_dump(),
        )
