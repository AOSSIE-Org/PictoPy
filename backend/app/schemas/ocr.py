# Requires Python 3.10+ (CI targets 3.11/3.12) for PEP 604 `|` union annotations.
from pydantic import BaseModel, ConfigDict, Field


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
