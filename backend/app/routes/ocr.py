from __future__ import annotations

import os
import sqlite3
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict

from app.database.folders import db_get_all_folders
from app.database.images import db_get_image_by_id
from app.logging.setup_logging import get_logger
from app.schemas.ocr import ErrorResponse, OCRExtractRequest
from app.utils.ocr import (
    OCRNotAvailableError,
    extract_text_from_image,
    get_ocr_engine_status,
)

router = APIRouter()
logger = get_logger(__name__)


class OCRTextLine(BaseModel):
    text: str
    confidence: float | None = None
    box: list[int] | None = None


class OCRExtractData(BaseModel):
    image_id: str | None = None
    text: str
    lines: list[OCRTextLine] = []
    engine_used: str
    cached: bool = False


class OCRExtractResponse(BaseModel):
    success: bool = True
    message: str
    data: OCRExtractData | None = None


class OCRStatusData(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    available: bool
    active_engine: str | None = None
    supported_engines: list[str] = []
    model_installed: bool = False


class OCRStatusResponse(BaseModel):
    success: bool = True
    message: str
    data: OCRStatusData


def _error_detail(error: str, message: str) -> dict[str, Any]:
    return ErrorResponse(success=False, error=error, message=message).model_dump()


def _is_path_in_indexed_folders(image_path: str) -> bool:
    """Verify the resolved target path resides inside an indexed folder."""
    real_target = os.path.normcase(os.path.realpath(image_path))
    for folder_path in db_get_all_folders():
        real_folder = os.path.normcase(os.path.realpath(folder_path))
        try:
            if (
                os.path.commonpath([real_target, real_folder]) == real_folder
                and real_target != real_folder
            ):
                return True
        except ValueError:
            continue
    return False


@router.get(
    "/status",
    response_model=OCRStatusResponse,
    responses={500: {"model": ErrorResponse}},
    summary="Get OCR engine status and availability",
)
def get_ocr_status() -> OCRStatusResponse:
    """Returns whether OCR is available, what engines are supported, and which is active."""
    try:
        status_info = get_ocr_engine_status()
        return OCRStatusResponse(
            success=True,
            message="OCR status retrieved successfully",
            data=OCRStatusData(
                available=status_info["available"],
                active_engine=status_info["active_engine"],
                supported_engines=status_info["supported_engines"],
                model_installed=status_info["model_installed"],
            ),
        )
    except Exception as e:
        logger.error(f"Error checking OCR status: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_error_detail("Internal server error", "Failed to check OCR status"),
        )


@router.post(
    "/extract",
    response_model=OCRExtractResponse,
    responses={
        400: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
    summary="Extract text from an image using local OCR",
)
def extract_ocr_text(request: OCRExtractRequest) -> OCRExtractResponse:
    """
    Extract text from an image by image_id or filesystem path in real time.
    """
    image_path: str | None = request.image_path
    image_id: str | None = request.image_id

    # If image_id provided, look up canonical image path from DB
    if image_id:
        try:
            image = db_get_image_by_id(image_id)
        except sqlite3.Error as e:
            logger.error(f"Database error looking up image '{image_id}': {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=_error_detail(
                    "Internal server error", "Failed to look up image"
                ),
            )
        if not image or not image.get("path"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=_error_detail("Not found", "Image not found"),
            )
        image_path = image["path"]
    elif image_path:
        try:
            in_indexed_folders = _is_path_in_indexed_folders(image_path)
        except sqlite3.Error as e:
            logger.error(f"Database error checking indexed folders: {e}")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=_error_detail(
                    "Internal server error", "Failed to verify image path"
                ),
            )
        if not in_indexed_folders:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=_error_detail(
                    "Forbidden", "Image path is outside indexed folders"
                ),
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_error_detail(
                "Bad request", "Either 'image_id' or 'image_path' must be provided"
            ),
        )

    if not os.path.isfile(image_path):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=_error_detail("Not found", "Image file not found"),
        )

    try:
        extraction = extract_text_from_image(image_path)
    except OCRNotAvailableError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_error_detail("OCR unavailable", str(e)),
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_error_detail("Invalid image", str(e)),
        )
    except Exception as e:
        logger.error(f"Failed to perform OCR on image '{image_path}': {e}")
        reason = str(e).replace(image_path, os.path.basename(image_path)).strip()
        msg = (
            f"OCR extraction failed: {type(e).__name__}: {reason}"
            if reason
            else f"OCR extraction failed: {type(e).__name__}"
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_error_detail("Internal server error", msg),
        )

    if extraction["engine_used"] == "failed":
        logger.error(f"All OCR engines failed for image '{image_path}'")
        raw_err = str(extraction.get("error") or "").strip()
        reason = raw_err.replace(image_path, os.path.basename(image_path))
        msg = f"OCR extraction failed: {reason}" if reason else "OCR extraction failed"
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_error_detail("OCR extraction failed", msg),
        )

    return OCRExtractResponse(
        success=True,
        message="Text extracted successfully in real time",
        data=OCRExtractData(
            image_id=image_id,
            text=extraction["text"],
            lines=extraction["lines"],
            engine_used=extraction["engine_used"],
            cached=bool(extraction.get("cached", False)),
        ),
    )
