import asyncio
from datetime import datetime, timezone
from typing import Callable, Dict, Optional, TypeVar

Entry = TypeVar("Entry")

# Task maps live in process memory, so the server has to run with one worker.
REAP_INTERVAL_SECONDS = 300


async def background_task_util_reap_forever(
    tasks: Dict[str, Entry],
    is_stale: Callable[[Entry, datetime], bool],
    on_reap: Optional[Callable[[Entry], None]] = None,
) -> None:
    """Periodically drop the entries `is_stale` flags, passing each to `on_reap`."""
    while True:
        await asyncio.sleep(REAP_INTERVAL_SECONDS)
        now = datetime.now(timezone.utc)
        stale = [tid for tid, entry in tasks.items() if is_stale(entry, now)]
        for tid in stale:
            entry = tasks.pop(tid, None)
            if entry is not None and on_reap is not None:
                on_reap(entry)
