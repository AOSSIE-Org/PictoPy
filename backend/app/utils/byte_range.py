"""
HTTP Range support for serving local media files.

The pinned Starlette's FileResponse ignores Range, and video players seek with
it, so the stream route answers ranges itself.
"""

from __future__ import annotations

import re
from typing import Iterator, Optional, Tuple

# Matches Starlette's FileResponse, so streaming costs what a plain send does.
STREAM_BLOCK_BYTES = 64 * 1024
# One range only: several would need a multipart reply, and players never ask.
_SINGLE_RANGE = re.compile(r"([0-9]*)-([0-9]*)")


class RangeNotSatisfiableError(ValueError):
    """The requested range starts at or beyond the end of the file."""


def byte_range_util_parse(
    header: Optional[str], size: int
) -> Optional[Tuple[int, int]]:
    """
    Resolve a Range header to inclusive (start, end) offsets.

    Returns None to serve the whole file, which RFC 9110 allows for anything
    this does not handle: no header, another unit, several ranges or bad syntax.
    """
    if not header:
        return None
    unit, _, spec = header.partition("=")
    if unit.strip().lower() != "bytes":
        return None
    match = _SINGLE_RANGE.fullmatch(spec.strip())
    if match is None:
        return None
    first, last = match.groups()
    if not first and not last:
        return None

    if not first:
        # Suffix form: the final N bytes.
        suffix = int(last)
        if suffix == 0 or size == 0:
            raise RangeNotSatisfiableError(header)
        return max(size - suffix, 0), size - 1

    start = int(first)
    if start >= size:
        raise RangeNotSatisfiableError(header)
    end = int(last) if last else size - 1
    if end < start:
        return None
    return start, min(end, size - 1)


def byte_range_util_iter_file(path: str, start: int, end: int) -> Iterator[bytes]:
    """Yield the inclusive byte range of a file without loading it whole."""
    remaining = end - start + 1
    with open(path, "rb") as handle:
        handle.seek(start)
        while remaining > 0:
            chunk = handle.read(min(STREAM_BLOCK_BYTES, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk
