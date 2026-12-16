from fastapi import APIRouter, HTTPException, status

from app.logging.setup_logging import get_logger
from app.schemas.storage import (
    ClearCacheResponse,
    ErrorResponse,
    StorageStatsResponse,
)
from app.utils.storage import storage_util_clear_cache, storage_util_get_stats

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
    responses={500: {"model": ErrorResponse}},
)
def clear_cache():
    """Clear regenerable cache (thumbnails + video frames).

    AI tags, face clusters, database records, models and the user's original
    files are left untouched.
    """
    try:
        reclaimed = storage_util_clear_cache()
        return ClearCacheResponse(
            success=True,
            message=f"Cleared cache, reclaimed {reclaimed} bytes",
            data={"reclaimed_bytes": reclaimed},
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
