"""How fast files are arriving, for the desktop to show."""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Deque, Tuple

# Long enough to be steady, short enough to notice better Wi-Fi.
_WINDOW_SECONDS = 5.0

# When something arrived, and how many bytes.
_arrivals: Deque[Tuple[float, int]] = deque()
_lock = threading.Lock()


def _forget_old(now: float) -> None:
    while _arrivals and now - _arrivals[0][0] > _WINDOW_SECONDS:
        _arrivals.popleft()


def receive_speed_reset() -> None:
    """Start over, so a new session doesn't show the speed of the last one."""
    with _lock:
        _arrivals.clear()


def receive_speed_count(size: int) -> None:
    with _lock:
        now = time.monotonic()
        _forget_old(now)
        _arrivals.append((now, size))


def receive_speed_bits_per_second() -> int:
    """The average of the last seconds, or 0 when nothing arrives."""
    with _lock:
        now = time.monotonic()
        _forget_old(now)
        if not _arrivals:
            return 0
        # The first instant of a transfer says little, so it counts as a second.
        seconds = max(1.0, now - _arrivals[0][0])
        return round(sum(size for _, size in _arrivals) * 8 / seconds)
