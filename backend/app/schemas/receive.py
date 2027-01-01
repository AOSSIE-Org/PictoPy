from typing import List, Optional

from pydantic import BaseModel

from app.receive.registry import ReceiveState
from app.receive.uploads import FailReason, FileState

# ##############################
# Response Models
# ##############################


class ReceiveUrl(BaseModel):
    """One address for the QR code. The link's secret is in its fragment."""

    interface: str
    ip: str
    url: str


class ReceiveFileData(BaseModel):
    name: str
    size: int
    received: int
    state: FileState
    # Only for a file that failed.
    reason: Optional[FailReason] = None


class ReceiveSessionData(BaseModel):
    id: str
    state: ReceiveState
    # When the session ends by itself unless something happens before that.
    expires_at: str
    # The phone went quiet during a transfer. It can still come back.
    is_paused: bool
    # Only while waiting for a phone; afterwards neither lets anyone in.
    code: Optional[str] = None
    # One entry per candidate interface: which of them a phone can actually
    # reach depends on the network, so the caller picks.
    urls: List[ReceiveUrl]
    device_name: Optional[str] = None
    file_count: Optional[int] = None
    total_bytes: Optional[int] = None
    # The average of the last few seconds, 0 when nothing arrives.
    bits_per_second: int
    files: List[ReceiveFileData]


class ReceiveSessionResponse(BaseModel):
    success: bool
    message: str
    data: ReceiveSessionData


class ErrorResponse(BaseModel):
    success: bool = False
    message: str
    error: str


class ReceiveErrorResponseEnvelope(BaseModel):
    """How an ErrorResponse reaches the client: HTTPException nests it."""

    detail: ErrorResponse
