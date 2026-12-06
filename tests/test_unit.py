#!/usr/bin/env python3
"""Unit tests for isolated helper functions."""

from __future__ import annotations

import datetime
import hashlib
import io
import logging
import urllib.request

import pytest

from py3createtorrent import (
    KIB,
    MIB,
    calculate_piece_length,
    is_power_of_two,
    merkle_root,
    parse_nodes,
    resolve_trackers,
)
from py3createtorrent._version import _get_version  # type: ignore
from py3createtorrent.cli import parse_date
from py3createtorrent.torrent import MAX_TRACKERS_RESPONSE_BYTES


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (-1, False),
        (0, False),
        (1, True),
        (2, True),
        (3, False),
        (16 * KIB, True),
        (17 * KIB, False),
    ],
)
def test_is_power_of_two(value: int, expected: bool) -> None:
    assert is_power_of_two(value) is expected


def test_calculate_piece_length_invalid() -> None:
    with pytest.raises(ValueError, match="Size must be"):
        calculate_piece_length(0)


def test_get_version() -> None:
    version = _get_version()
    assert version != "unknown"
    assert version.startswith("2.")


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        (1, 16 * KIB),
        (16 * KIB - 1, 16 * KIB),
        (16 * KIB, 16 * KIB),
        (10 * MIB, 256 * KIB),
        (1000 * 1024 * MIB, 64 * MIB),  # Capped at 64 MiB
    ],
)
def test_calculate_piece_length_bounds(size: int, expected: int) -> None:
    result = calculate_piece_length(size)
    assert is_power_of_two(result)
    assert result == expected


def test_merkle_root_empty() -> None:
    # Depth 0 empty hash is 32 zero bytes
    assert merkle_root([]) == b"\x00" * 32


def test_merkle_root_two_leaves() -> None:
    a = hashlib.sha256(b"a", usedforsecurity=False).digest()
    b = hashlib.sha256(b"b", usedforsecurity=False).digest()
    expected = hashlib.sha256(a + b, usedforsecurity=False).digest()
    assert merkle_root([a, b]) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("0", datetime.datetime(1970, 1, 1, 0, 0, tzinfo=datetime.UTC), id="str_epoch_zero"),
        pytest.param("1337", datetime.datetime.fromtimestamp(1337, tz=datetime.UTC), id="str_timestamp"),
        pytest.param(" 1337 ", datetime.datetime.fromtimestamp(1337, tz=datetime.UTC), id="str_timestamp_whitespace"),
        pytest.param(
            "2026-11-28T14:30:00Z",
            datetime.datetime(2026, 11, 28, 14, 30, 0, tzinfo=datetime.UTC),
            id="iso_utc_z",
        ),
        pytest.param(
            "2026-11-28T15:30:00+01:00",
            datetime.datetime(2026, 11, 28, 14, 30, 0, tzinfo=datetime.UTC),
            id="iso_with_offset",
        ),
        pytest.param(
            "2026-11-28 14:30",
            datetime.datetime(2026, 11, 28, 14, 30),
            id="iso_local_minutes",
        ),
        pytest.param(
            "2026-11-28",
            datetime.datetime(2026, 11, 28),
            id="iso_local_date_only",
        ),
    ],
)
def test_parse_date_valid(raw: str, expected: datetime.datetime) -> None:
    result = parse_date(raw)
    assert result is not None
    assert int(result.timestamp()) == int(expected.timestamp())


def test_parse_date_now() -> None:
    before = datetime.datetime.now(datetime.UTC)
    result = parse_date("now")
    after = datetime.datetime.now(datetime.UTC)

    assert result is not None
    assert before <= result <= after


@pytest.mark.parametrize("raw", ["disabled", " DISABLED "])
def test_parse_date_disabled(raw: str) -> None:
    assert parse_date(raw) is None


@pytest.mark.parametrize("raw", ["-1", " -1 "])
def test_parse_date_deprecated_now(raw: str, caplog: pytest.LogCaptureFixture) -> None:
    before = datetime.datetime.now(datetime.UTC)
    with caplog.at_level(logging.WARNING):
        result = parse_date(raw)
    after = datetime.datetime.now(datetime.UTC)

    assert result is not None
    assert before <= result <= after
    assert "deprecated" in caplog.text


@pytest.mark.parametrize("raw", ["-2", " -2 "])
def test_parse_date_deprecated_disabled(raw: str, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        result = parse_date(raw)

    assert result is None
    assert "deprecated" in caplog.text


@pytest.mark.parametrize(
    "invalid_date",
    [
        pytest.param("-3", id="negative_str"),
        pytest.param("", id="empty_str"),
        pytest.param("not-a-date", id="garbage_str"),
        pytest.param("2026-13-45", id="invalid_calendar_date"),
        pytest.param("1969-12-31T23:59:59Z", id="before_unix_epoch"),
    ],
)
def test_parse_date_invalid(invalid_date: str) -> None:
    with pytest.raises(ValueError, match="Invalid date"):
        parse_date(invalid_date)


def test_parse_nodes_valid() -> None:
    assert parse_nodes(["127.0.0.1,6881", " router.bittorrent.com , 6881 "], private=False) == [
        ["127.0.0.1", 6881],
        ["router.bittorrent.com", 6881],
    ]


def test_resolve_trackers_best_and_dedup(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_body = b"http://t1.example/announce\n\nhttp://t2.example/announce\nhttp://t3.example/announce\n"

    def fake_urlopen(url: str, timeout: int = 15) -> io.BytesIO:
        assert url == "https://example.com/trackers.txt"
        return io.BytesIO(fake_body)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    result = resolve_trackers(
        ["http://t2.example/announce", "best2", "best0", "http://t1.example/announce"],
        best_trackers_url="https://example.com/trackers.txt",
    )
    # Order preserved, duplicates removed, best0 ignored
    assert result == ["http://t2.example/announce", "http://t1.example/announce"]


def test_resolve_trackers_empty_url_raises() -> None:
    with pytest.raises(ValueError, match="Best trackers URL must not be empty"):
        resolve_trackers(["best3"], best_trackers_url="   ")


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://example.com/trackers.txt",
        "file:///etc/passwd",
        "ftp://example.com/trackers.txt",
        "https://",
        "example.com/trackers.txt",
    ],
)
def test_resolve_trackers_rejects_non_https_url(bad_url: str) -> None:
    with pytest.raises(ValueError, match="Best trackers URL must use HTTPS"):
        resolve_trackers(["best2"], best_trackers_url=bad_url)


def test_resolve_trackers_response_too_large_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    oversized_body = b"a" * (MAX_TRACKERS_RESPONSE_BYTES + 1)

    def fake_urlopen(url: str, timeout: int = 15) -> io.BytesIO:
        assert url == "https://example.com/trackers.txt"
        return io.BytesIO(oversized_body)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(ValueError, match="exceeds maximum allowed size"):
        resolve_trackers(["best1"], best_trackers_url="https://example.com/trackers.txt")
