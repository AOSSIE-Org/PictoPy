import sqlite3
import uuid
from pathlib import Path

import pytest
from platformdirs import user_data_dir

from app.database.connection import DATABASE_PATH


def _missing_dir_in_library() -> Path:
    # SQLite can't create a file in a folder that doesn't exist, so these tests
    # can't write to the library even if the guard is gone.
    probe = Path(user_data_dir("PictoPy")) / f"pytest-guard-{uuid.uuid4().hex}"
    assert not probe.exists()
    return probe


def test_queries_use_a_database_outside_the_user_library() -> None:
    # conftest checks the file name; this checks where the connection module's
    # copy of the path lands, resolving symlinks the way SQLite would.
    library_dir = Path(user_data_dir("PictoPy")).resolve()
    resolved = Path(DATABASE_PATH).resolve()
    # is_relative_to, unlike os.path.commonpath, does not raise across Windows drives.
    assert not resolved.is_relative_to(library_dir)


def test_connecting_inside_the_user_library_is_refused() -> None:
    with pytest.raises(RuntimeError, match="live PictoPy library"):
        sqlite3.connect(_missing_dir_in_library() / "PictoPy.db")


def test_a_symlink_into_the_user_library_is_refused(tmp_path: Path) -> None:
    link = tmp_path / "library"
    try:
        link.symlink_to(_missing_dir_in_library(), target_is_directory=True)
    except OSError:
        pytest.skip("creating symlinks needs extra rights on this platform")

    with pytest.raises(RuntimeError, match="live PictoPy library"):
        sqlite3.connect(link / "PictoPy.db")


def test_a_file_uri_into_the_user_library_is_refused() -> None:
    uri = (_missing_dir_in_library() / "PictoPy.db").as_uri()

    with pytest.raises(RuntimeError, match="live PictoPy library"):
        sqlite3.connect(f"{uri}?mode=rwc", uri=True)


def test_databases_outside_the_library_still_open(tmp_path: Path) -> None:
    sqlite3.connect(":memory:").close()
    sqlite3.connect(tmp_path / "scratch.db").close()
