"""
The localhost control surface: what the desktop UI sends and is told back.

The public viewer is covered separately in test_share_routes.py.
"""

import os
import tempfile
from typing import Dict, Iterator, Optional
from unittest.mock import AsyncMock

import bcrypt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.database.albums import (
    db_create_album_images_table,
    db_create_albums_table,
    db_insert_album,
)
from app.routes.share import router as share_router
from app.schemas.share import EXPIRES_IN_MINUTES_MAX, CreateShareRequest, Share
from app.share.registry import (
    PASSWORD_MAX_BYTES,
    share_registry_clear,
    share_registry_count,
    share_registry_create,
)
from app.share.server import share_server_is_running
from app.utils.share import share_util_describe

PORT = 52125


@pytest.fixture(autouse=True)
def cheap_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """bcrypt's default work factor is the point in production, waste here."""
    gensalt = bcrypt.gensalt
    monkeypatch.setattr(bcrypt, "gensalt", lambda: gensalt(4))


@pytest.fixture(autouse=True)
def album_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """One album in a throwaway database, which is all describing a share reads."""
    db_fd, db_path = tempfile.mkstemp()
    os.close(db_fd)
    monkeypatch.setattr("app.database.albums.DATABASE_PATH", db_path)
    monkeypatch.setattr("app.database.connection.DATABASE_PATH", db_path)

    db_create_albums_table()
    db_create_album_images_table()
    db_insert_album("album-1", "Trip to Goa", "", False, None)
    share_registry_clear()

    yield

    share_registry_clear()
    os.unlink(db_path)


class TestDescription:
    def test_an_open_share_is_reported_as_open(self) -> None:
        entry = share_registry_create("album-1")
        assert share_util_describe(entry, PORT)["is_protected"] is False

    def test_a_protected_share_is_flagged(self) -> None:
        entry = share_registry_create("album-1", password="hunter-two-two")
        assert share_util_describe(entry, PORT)["is_protected"] is True

    def test_the_description_fills_the_response_model(self) -> None:
        """
        Catches the two halves of a share drifting apart: the TypedDict the
        backend builds and the model the UI is promised.
        """
        entry = share_registry_create("album-1", password="hunter-two-two")
        share = Share(**share_util_describe(entry, PORT))
        assert share.token == entry.token
        assert share.is_protected is True

    def test_no_password_material_is_returned(self) -> None:
        entry = share_registry_create("album-1", password="hunter-two-two")
        described = share_util_describe(entry, PORT)
        assert "password" not in described
        assert "hunter-two-two" not in str(described)


class TestCreateRequest:
    def test_password_is_optional(self) -> None:
        assert CreateShareRequest().password is None

    def test_a_trivial_password_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            CreateShareRequest(password="ab")

    def test_a_password_past_the_bcrypt_limit_is_rejected(self) -> None:
        """
        Silently truncating at 72 bytes would set a password the user never
        typed, so it has to be refused at the door.
        """
        with pytest.raises(ValidationError):
            CreateShareRequest(password="a" * (PASSWORD_MAX_BYTES + 1))

    def test_the_limit_counts_bytes_not_characters(self) -> None:
        # Well under 72 characters, comfortably over 72 bytes.
        with pytest.raises(ValidationError):
            CreateShareRequest(password="é" * 40)

    def test_expiry_up_to_the_limit_is_accepted(self) -> None:
        request = CreateShareRequest(expires_in_minutes=EXPIRES_IN_MINUTES_MAX)
        assert request.expires_in_minutes == EXPIRES_IN_MINUTES_MAX

    def test_expiry_past_the_limit_is_rejected(self) -> None:
        with pytest.raises(ValidationError):
            CreateShareRequest(expires_in_minutes=EXPIRES_IN_MINUTES_MAX + 1)

    def test_no_expiry_is_not_held_to_the_limit(self) -> None:
        # "Until I stop it" sends no expiry; the ceiling only bounds timed shares.
        assert CreateShareRequest().expires_in_minutes is None
        assert CreateShareRequest(expires_in_minutes=None).expires_in_minutes is None


class TestCreateRoute:
    @pytest.mark.parametrize(
        "body", [{}, {"expires_in_minutes": None}], ids=["omitted", "null"]
    )
    def test_a_share_without_expiry_is_created(
        self, monkeypatch: pytest.MonkeyPatch, body: Dict[str, Optional[int]]
    ) -> None:
        start = AsyncMock(return_value=PORT)
        monkeypatch.setattr("app.utils.share.share_server_start", start)
        monkeypatch.setattr("app.routes.share.share_server_port", lambda: PORT)
        app = FastAPI()
        app.include_router(share_router, prefix="/share")

        response = TestClient(app).post("/share/albums/album-1", json=body)

        assert response.status_code == 200
        assert response.json()["data"]["expires_at"] is None
        start.assert_awaited_once()
        assert share_registry_count() == 1

    @pytest.mark.parametrize(
        "minutes",
        [EXPIRES_IN_MINUTES_MAX + 1, 5_000_000_000],
        ids=["just-over", "issue-1798"],
    )
    def test_oversized_expiry_is_422_and_never_starts_the_server(
        self, monkeypatch: pytest.MonkeyPatch, minutes: int
    ) -> None:
        """
        An expiry past year 9999 used to overflow only after the listener was
        up, leaving it bound to the LAN with nothing to serve.
        """
        start = AsyncMock()
        monkeypatch.setattr("app.utils.share.share_server_start", start)
        app = FastAPI()
        app.include_router(share_router, prefix="/share")

        response = TestClient(app).post(
            "/share/albums/album-1", json={"expires_in_minutes": minutes}
        )

        assert response.status_code == 422
        start.assert_not_called()
        assert not share_server_is_running()
        assert share_registry_count() == 0
