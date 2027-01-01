from pydantic import BaseModel


class ErrorResponse(BaseModel):
    success: bool = False
    message: str
    error: str


class ReceiveErrorResponseEnvelope(BaseModel):
    """How an ErrorResponse reaches the client: HTTPException nests it."""

    detail: ErrorResponse
