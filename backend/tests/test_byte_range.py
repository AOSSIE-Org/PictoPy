import os

import pytest

from app.utils.byte_range import (
    STREAM_BLOCK_BYTES,
    RangeNotSatisfiableError,
    byte_range_util_iter_file,
    byte_range_util_parse,
)

SIZE = 1000


class TestParse:
    @pytest.mark.parametrize(
        "header, expected",
        [
            ("bytes=0-99", (0, 99)),
            ("bytes=500-", (500, 999)),
            ("bytes=-10", (990, 999)),
            ("bytes=990-5000", (990, 999)),
            ("bytes=-5000", (0, 999)),
            ("BYTES = 1-2", (1, 2)),
        ],
    )
    def test_resolves_single_ranges(self, header, expected):
        assert byte_range_util_parse(header, SIZE) == expected

    @pytest.mark.parametrize(
        "header",
        [
            None,
            "",
            "items=0-1",
            "bytes=0-1,5-6",
            "bytes=abc",
            "bytes=-",
            "bytes=9-3",
            "bytes=²-3",
        ],
    )
    def test_falls_back_to_the_whole_file(self, header):
        assert byte_range_util_parse(header, SIZE) is None

    @pytest.mark.parametrize("header", ["bytes=1000-", "bytes=5000-6000", "bytes=-0"])
    def test_rejects_unsatisfiable_ranges(self, header):
        with pytest.raises(RangeNotSatisfiableError):
            byte_range_util_parse(header, SIZE)

    def test_any_range_of_an_empty_file_is_unsatisfiable(self):
        with pytest.raises(RangeNotSatisfiableError):
            byte_range_util_parse("bytes=-10", 0)


class TestIterFile:
    def test_yields_exactly_the_inclusive_range(self, tmp_path):
        path = tmp_path / "data.bin"
        content = os.urandom(STREAM_BLOCK_BYTES * 2 + 123)
        path.write_bytes(content)

        start, end = 10, STREAM_BLOCK_BYTES + 50
        chunks = list(byte_range_util_iter_file(str(path), start, end))

        assert b"".join(chunks) == content[start : end + 1]
        assert all(len(chunk) <= STREAM_BLOCK_BYTES for chunk in chunks)

    def test_stops_at_end_of_file(self, tmp_path):
        path = tmp_path / "short.bin"
        path.write_bytes(b"abc")
        assert b"".join(byte_range_util_iter_file(str(path), 1, 99)) == b"bc"
