from copy import deepcopy
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import TypeAdapter, ValidationError
from starlette.datastructures import State
from app.database.metadata import db_get_metadata, db_update_metadata
from app.logging.setup_logging import get_logger
from app.routes.dependencies import get_state, request_metadata_export
from app.schemas.user_preferences import (
    GetUserPreferencesResponse,
    UpdateUserPreferencesRequest,
    UpdateUserPreferencesResponse,
    UserPreferencesData,
    ErrorResponse,
)

router = APIRouter()
logger = get_logger(__name__)


def _deep_merge(base: Dict[str, Any], updates: Dict[str, Any]) -> Dict[str, Any]:
    """Merge nested dicts recursively; scalars in `updates` win."""
    merged = dict(base)
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _load_preferences(metadata: Optional[Dict[str, Any]]) -> UserPreferencesData:
    """
    Build preferences from the stored blob, falling back to defaults.

    Stored values predate newer fields and may be stale or hand-edited, so a
    validation failure yields defaults rather than a 500.
    """
    stored = (metadata or {}).get("user_preferences") or {}
    try:
        return UserPreferencesData.model_validate(stored)
    except ValueError as e:
        logger.warning(f"Stored user preferences are invalid, using defaults: {e}")
        return UserPreferencesData()


def _repair_preferences(stored: Any) -> Dict[str, Any]:
    """Discard invalid stored fields while keeping valid sibling values."""
    if not isinstance(stored, dict):
        return {}

    repaired = deepcopy(stored)
    while True:
        try:
            UserPreferencesData.model_validate(repaired)
            return repaired
        except ValidationError as error:
            previous = deepcopy(repaired)
            for issue in error.errors():
                path = issue["loc"]
                if path == ("memories",):
                    memories = repaired.get("memories")
                    if isinstance(memories, dict):
                        defaults = UserPreferencesData().memories
                        min_images = TypeAdapter(int).validate_python(
                            memories.get("min_images", defaults.min_images)
                        )
                        memories["max_images"] = max(defaults.max_images, min_images)
                    else:
                        repaired.pop("memories", None)
                    continue

                parent = repaired
                for key in path[:-1]:
                    parent = parent[key]
                parent.pop(path[-1], None)
            if repaired == previous:
                return repaired


@router.get(
    "/",
    response_model=GetUserPreferencesResponse,
    responses={code: {"model": ErrorResponse} for code in [500]},
)
def get_user_preferences():
    """Get user preferences from metadata."""
    try:
        return GetUserPreferencesResponse(
            success=True,
            message="Successfully retrieved user preferences",
            user_preferences=_load_preferences(db_get_metadata()),
        )

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=ErrorResponse(
                success=False,
                error="Internal server error",
                message=f"Unable to retrieve user preferences: {str(e)}",
            ).model_dump(),
        )


@router.put(
    "/",
    response_model=UpdateUserPreferencesResponse,
    responses={code: {"model": ErrorResponse} for code in [400, 500]},
)
def update_user_preferences(
    request: UpdateUserPreferencesRequest, app_state: State = Depends(get_state)
):
    """Update user preferences in metadata."""
    try:
        # exclude_unset keeps this a genuine partial update: fields the caller
        # omitted are absent, not None, so they never overwrite stored values.
        updates = request.model_dump(exclude_unset=True, exclude_none=True)
        if not updates:
            raise ValueError("At least one preference field must be provided")

        metadata = db_get_metadata() or {}
        current = metadata.get("user_preferences") or {}
        if not isinstance(current, dict):
            current = {}
        merged = _deep_merge(current, updates)
        # A patch can repair invalid stored values without resetting them.
        try:
            user_preferences = UserPreferencesData.model_validate(merged)
        except ValueError:
            repaired = _repair_preferences(current)
            if repaired == current:
                raise
            merged = _deep_merge(repaired, updates)
            user_preferences = UserPreferencesData.model_validate(merged)

        metadata["user_preferences"] = merged
        if not db_update_metadata(metadata):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=ErrorResponse(
                    success=False,
                    error="Update Failed",
                    message="Failed to update user preferences.",
                ).model_dump(),
            )

        # Turning export on catches the library up without waiting for a sync.
        if updates.get("Metadata_Export") is True:
            request_metadata_export(app_state)

        return UpdateUserPreferencesResponse(
            success=True,
            message="Successfully updated user preferences",
            user_preferences=user_preferences,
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
                message=f"Unable to update user preferences: {str(e)}",
            ).model_dump(),
        )
