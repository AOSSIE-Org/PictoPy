"""
The receive server: a FastAPI app that takes photos from a phone on the LAN.

Separate from the main backend, which must never leave localhost, and from the
album share server, which is read-only.
"""
