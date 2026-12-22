from fastapi import APIRouter, HTTPException, status

from app.logging.setup_logging import get_logger
from app.schemas.storage import (
    ClearCacheResponse,
    ErrorResponse,
    StorageStatsResponse,
)
from app.utils.storage import (
    CacheClearFailed,
    CacheClearRejected,
    storage_util_clear_cache,
    storage_util_get_stats,
)

logger = get_logger(__name__)
router = APIRouter()


@router.get(
    "/stats",
    response_model=StorageStatsResponse,
    responses={500: {"model": ErrorResponse}},
)
def get_storage_stats():
    """Report PictoPy's storage footprint and the user's indexed library size.

    Library figures (photos vs videos) are read-only; cache figures cover the
    clearable thumbnail and video-frame caches.
    """
    try:
        data = storage_util_get_stats()
        return StorageStatsResponse(
            success=True,
            message="Successfully retrieved storage stats",
            data=data,
        )
    except Exception as e:
        logger.error(f"Failed to get storage stats: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=ErrorResponse(
                success=False,
                error="Internal server error",
                message=f"Unable to get storage stats: {str(e)}",
            ).model_dump(),
        )


@router.post(
    "/clear-cache",
    response_model=ClearCacheResponse,
    responses={
        409: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
def clear_cache():
    """Clear regenerable cache (thumbnails + video frames).

    The freed space stays freed; PictoPy rebuilds a thumbnail the next time it
    processes that file. AI tags, face clusters, database records, models and
    the user's original files are left untouched.
    """
    try:
        reclaimed, ok = storage_util_clear_cache()
        if not ok:
            # Deletion partially failed; report it instead of a false success.
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=ErrorResponse(
                    success=False,
                    error="Internal server error",
                    message="Cache clear failed or was incomplete; some files "
                    "could not be removed.",
                ).model_dump(),
            )

        return ClearCacheResponse(
            success=True,
            message=f"Cleared cache, reclaimed {reclaimed} bytes",
            data={"reclaimed_bytes": reclaimed},
        )
    except HTTPException:
        raise
    except CacheClearRejected as e:
        # Cache folder holds indexed originals; refuse rather than delete them.
        logger.warning(f"Cache clear rejected: {e}")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=ErrorResponse(
                success=False,
                error="Cache clear rejected",
                message=str(e),
            ).model_dump(),
        )
    except CacheClearFailed as e:
        # Could not verify safety or purge did not complete; nothing is a
        # false success.
        logger.error(f"Cache clear failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=ErrorResponse(
                success=False,
                error="Internal server error",
                message=str(e),
            ).model_dump(),
        )
    except Exception as e:
        logger.error(f"Failed to clear cache: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=ErrorResponse(
                success=False,
                error="Internal server error",
                message=f"Unable to clear cache: {str(e)}",
            ).model_dump(),
        )
