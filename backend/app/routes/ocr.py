from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, status

from app.database.images import db_get_image_by_id
from app.logging.setup_logging import get_logger
from app.schemas.ocr import (
    ErrorResponse,
    OCRExtractData,
    OCRExtractRequest,
    OCRExtractResponse,
    OCRStatusData,
    OCRStatusResponse,
)
from app.utils.ocr import (
    OCRNotAvailableError,
    extract_text_from_image,
    get_ocr_engine_status,
)

router = APIRouter()
logger = get_logger(__name__)


@router.get(
    "/status",
    response_model=OCRStatusResponse,
    responses={500: {"model": ErrorResponse}},
    summary="Get OCR engine status and availability",
)
def get_ocr_status():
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
            detail=f"Failed to check OCR status: {e!s}",
        )


@router.post(
    "/extract",
    response_model=OCRExtractResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
    summary="Extract text from an image using local OCR",
)
def extract_ocr_text(request: OCRExtractRequest):
    """
    Extract text from an image by image_id or filesystem path in real time.
    """
    image_path: str | None = request.image_path
    image_id: str | None = request.image_id

    # If image_id provided, look up canonical image path from DB
    if image_id:
        image = db_get_image_by_id(image_id)
        if image and image.get("path"):
            image_path = image.get("path")
        elif not image_path:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Image with id '{image_id}' not found",
            )

    if not image_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Either 'image_id' or 'image_path' must be provided",
        )

    if not os.path.exists(image_path):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Image file not found at path: {image_path}",
        )

    try:
        extraction = extract_text_from_image(image_path)
    except OCRNotAvailableError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        logger.error(f"Failed to perform OCR on image '{image_path}': {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"OCR extraction failed: {e!s}",
        )

    return OCRExtractResponse(
        success=True,
        message="Text extracted successfully in real time",
        data=OCRExtractData(
            image_id=image_id,
            text=extraction["text"],
            lines=extraction["lines"],
            engine_used=extraction["engine_used"],
            cached=False,
        ),
    )
