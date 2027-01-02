"""
The receive FastAPI application.

Bound to 0.0.0.0, so every route mounted here is reachable by any device that
can route to this machine. Keep the surface as small as the phone page needs.
"""

from __future__ import annotations

import asyncio

from fastapi import FastAPI

from app.receive.routes import router as receive_routes

# Each piece of a file is held in memory until it is complete, so this is what
# limits how much memory receiving can use.
_CHUNKS_AT_ONCE = 4


def create_receive_app() -> FastAPI:
    # No CORS middleware, so no other website can talk to this server through
    # the phone's browser. No interactive docs, which would list every route.
    app = FastAPI(
        title="PictoPy Receive",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.chunk_slots = asyncio.Semaphore(_CHUNKS_AT_ONCE)
    app.include_router(receive_routes)
    return app
