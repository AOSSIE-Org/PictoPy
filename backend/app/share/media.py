"""
Resolving an image request against a share.

The receiver only ever sends IDs. Turning an ID into a path happens here, and
only after the image has been confirmed to belong to the shared album — without
that check a share token would be a read handle over the whole images table.
"""

from __future__ import annotations

import os
from typing import NamedTuple

from app.database.albums import (
    db_album_contains_image,
    db_get_album,
    db_get_album_images,
)
from app.database.images import db_get_image_by_id


class ResolvedMedia(NamedTuple):
    path: str
    is_original: bool


def share_media_album_name(album_id: str) -> str | None:
    """
    The album's display name, or None if it has been deleted since sharing.

    `is_locked` is deliberately ignored: an album's local lock is a separate
    concern from network sharing, which carries its own authorization.
    """
    album = db_get_album(album_id)
    return album["album_name"] if album else None


def share_media_image_ids(album_id: str) -> list[str]:
    return db_get_album_images(album_id)


def share_media_resolve_media(
    album_id: str, image_id: str, *, thumbnail: bool
) -> ResolvedMedia | None:
    """The file backing one image of a shared album and whether it is an original.

    Returns None if the image is not part of that album, is unknown, or has vanished
    from disk since indexing.
    """
    if not db_album_contains_image(album_id, image_id):
        return None

    image = db_get_image_by_id(image_id)
    if not image:
        return None

    if thumbnail:
        thumb_path = image.get("thumbnailPath")
        if thumb_path and os.path.isfile(thumb_path):
            return ResolvedMedia(thumb_path, False)
        # A thumbnail can be missing for an image indexed before it was generated
        # or if the thumbnail file was deleted; the original is a substitute.
        orig_path = image.get("path")
        if orig_path and os.path.isfile(orig_path):
            return ResolvedMedia(orig_path, True)
        return None

    orig_path = image.get("path")
    if orig_path and os.path.isfile(orig_path):
        return ResolvedMedia(orig_path, True)
    return None


def share_media_resolve_path(
    album_id: str, image_id: str, *, thumbnail: bool
) -> str | None:
    """
    The file backing one image of a shared album, or None if it is not part of
    that album, is unknown, or has vanished from disk since indexing.
    """
    resolved = share_media_resolve_media(album_id, image_id, thumbnail=thumbnail)
    return resolved.path if resolved else None
