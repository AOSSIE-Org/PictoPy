from __future__ import annotations

from pydantic import BaseModel


class ErrorResponse(BaseModel):
    success: bool = False
    message: str
    error: str


class MediaSize(BaseModel):
    bytes: int
    count: int


class LibraryStorage(BaseModel):
    photos: MediaSize
    videos: MediaSize


class CacheStorage(BaseModel):
    thumbnails: MediaSize
    video_frames: MediaSize
    total_bytes: int


class StorageStatsData(BaseModel):
    library: LibraryStorage
    cache: CacheStorage
    database_bytes: int
    models_bytes: int


class StorageStatsResponse(BaseModel):
    success: bool
    message: str
    data: StorageStatsData


class ClearCacheData(BaseModel):
    reclaimed_bytes: int
    # Thumbnails rebuild in the background after clearing; this flags that the
    # regeneration pass was started so the UI can tell the user.
    regenerating: bool = False


class ClearCacheResponse(BaseModel):
    success: bool
    message: str
    data: ClearCacheData
