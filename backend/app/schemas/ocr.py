# Requires Python 3.10+ (CI targets 3.11/3.12) for PEP 604 `|` union annotations.
from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    success: bool = False
    message: str
    error: str


class OCRExtractRequest(BaseModel):
    image_id: str | None = Field(
        None, description="Unique ID of the image in the library"
    )
    image_path: str | None = Field(
        None, description="Absolute filesystem path to the image"
    )
