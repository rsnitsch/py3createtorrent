#!/usr/bin/env python3
"""Unit and integration tests for magnet URI specification parsing and generation."""

from __future__ import annotations

import hashlib
import urllib.parse
from pathlib import Path
from typing import Any

import pytest
from bencodepy import bencode

from py3createtorrent import (
    DEFAULT_MAGNET_SPEC,
    MagnetField,
    MagnetSpecItem,
    MagnetUriSpec,
    ProtocolVersion,
    TorrentSpec,
    build_magnet_uri,
    create_torrent,
    parse_magnet_uri_spec,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", MagnetUriSpec()),
        ("   ", MagnetUriSpec()),
        ("dn", MagnetUriSpec((MagnetSpecItem(MagnetField.NAME),))),
        ("xl", MagnetUriSpec((MagnetSpecItem(MagnetField.SIZE),))),
        (
            "t1,xl",
            MagnetUriSpec(
                (
                    MagnetSpecItem(MagnetField.TRACKERS, limit=1),
                    MagnetSpecItem(MagnetField.SIZE),
                )
            ),
        ),
        (
            "dn,t3,ws2,xl",
            MagnetUriSpec(
                (
                    MagnetSpecItem(MagnetField.NAME),
                    MagnetSpecItem(MagnetField.TRACKERS, limit=3),
                    MagnetSpecItem(MagnetField.WEBSEEDS, limit=2),
                    MagnetSpecItem(MagnetField.SIZE),
                )
            ),
        ),
        (
            " DN , T2 , WS0 , XL ",
            MagnetUriSpec(
                (
                    MagnetSpecItem(MagnetField.NAME),
                    MagnetSpecItem(MagnetField.TRACKERS, limit=2),
                    MagnetSpecItem(MagnetField.WEBSEEDS, limit=0),
                    MagnetSpecItem(MagnetField.SIZE),
                )
            ),
        ),
        (
            DEFAULT_MAGNET_SPEC,
            MagnetUriSpec(
                (
                    MagnetSpecItem(MagnetField.TRACKERS, limit=1),
                    MagnetSpecItem(MagnetField.NAME),
                    MagnetSpecItem(MagnetField.SIZE),
                )
            ),
        ),
    ],
)
def test_parse_magnet_uri_spec_valid(raw: str, expected: MagnetUriSpec) -> None:
    assert parse_magnet_uri_spec(raw) == expected


@pytest.mark.parametrize(
    "invalid",
    [
        "xt",
        "XT",
        "xt,dn",
        "dn,xt,xl",
        "foo",
        "t",
        "ws",
        "t-1",
        "ws-2",
        "dn,,xl",
        "dn,",
        ",xl",
    ],
)
def test_parse_magnet_uri_spec_invalid(invalid: str) -> None:
    with pytest.raises(ValueError, match="Invalid magnet specification"):
        parse_magnet_uri_spec(invalid)


@pytest.mark.parametrize(
    "duplicate",
    [
        "dn,dn",
        "XL,xl",
        "t1,xl,t2",
        "ws1,ws0",
    ],
)
def test_parse_magnet_uri_spec_duplicate_raises(duplicate: str) -> None:
    with pytest.raises(ValueError, match="Duplicate magnet specification token"):
        parse_magnet_uri_spec(duplicate)


@pytest.mark.parametrize("protocol", [ProtocolVersion.V1, ProtocolVersion.V2, ProtocolVersion.HYBRID])
def test_build_magnet_uri_protocols_xt_only(sample_file: Path, tmp_path: Path, protocol: ProtocolVersion) -> None:
    spec = TorrentSpec(target=sample_file, output=tmp_path, protocol=protocol)
    _, metainfo, _ = create_torrent(spec)

    info_bencoded: bytes = bencode(metainfo["info"])  # type: ignore[no-untyped-call]
    v1_hash = hashlib.sha1(info_bencoded, usedforsecurity=False).hexdigest()
    v2_hash = hashlib.sha256(info_bencoded, usedforsecurity=False).hexdigest()

    uri = build_magnet_uri(metainfo, MagnetUriSpec())

    if protocol == ProtocolVersion.V1:
        assert uri == f"magnet:?xt=urn:btih:{v1_hash}"
    elif protocol == ProtocolVersion.V2:
        assert uri == f"magnet:?xt=urn:btmh:1220{v2_hash}"
    else:
        assert uri == f"magnet:?xt=urn:btih:{v1_hash}&xt=urn:btmh:1220{v2_hash}"


def test_build_magnet_uri_all_fields_and_limits(sample_file: Path, tmp_path: Path) -> None:
    trackers = [
        "udp://tracker1.example.com:1337/announce",
        "http://tracker2.example.com:8080/announce",
        "http://tracker3.example.com:8080/announce",
    ]
    webseeds = [
        "https://seed1.example.com/files/",
        "https://seed2.example.com/files/",
    ]
    spec = TorrentSpec(
        target=sample_file,
        output=tmp_path,
        protocol=ProtocolVersion.V1,
        name="My Release (2026)",
        trackers=trackers,
        webseeds=webseeds,
    )
    _, metainfo, total_size = create_torrent(spec)

    magnet_spec = parse_magnet_uri_spec("dn,t2,ws1,xl")
    uri = build_magnet_uri(metainfo, magnet_spec)

    assert uri.startswith("magnet:?xt=urn:btih:")
    query = urllib.parse.parse_qs(uri.removeprefix("magnet:?"), keep_blank_values=True)
    assert query["dn"] == ["My Release (2026)"]
    assert query["xl"] == [str(total_size)]
    assert query["tr"] == trackers[:2]
    assert query["ws"] == webseeds[:1]


def test_build_magnet_uri_preserves_spec_order(sample_file: Path, tmp_path: Path) -> None:
    spec = TorrentSpec(
        target=sample_file,
        output=tmp_path,
        protocol=ProtocolVersion.V1,
        name="Ordered",
        trackers=["http://t1.example/announce"],
        webseeds=["https://ws1.example/files/"],
    )
    _, metainfo, _ = create_torrent(spec)

    uri = build_magnet_uri(metainfo, parse_magnet_uri_spec("xl,ws1,dn,t1"))
    keys = [param.split("=", 1)[0] for param in uri.removeprefix("magnet:?").split("&")]
    assert keys == ["xt", "xl", "ws", "dn", "tr"]


def test_build_magnet_uri_zero_limits_omit_trackers_and_webseeds(sample_file: Path, tmp_path: Path) -> None:
    spec = TorrentSpec(
        target=sample_file,
        output=tmp_path,
        protocol=ProtocolVersion.V1,
        trackers=["http://t1.example/announce"],
        webseeds=["https://ws1.example/files/"],
    )
    _, metainfo, _ = create_torrent(spec)

    uri = build_magnet_uri(metainfo, parse_magnet_uri_spec("t0,ws0"))
    assert "&tr=" not in uri
    assert "&ws=" not in uri


def test_build_magnet_uri_single_tracker_and_string_webseed(sample_file: Path, tmp_path: Path) -> None:
    spec = TorrentSpec(
        target=sample_file,
        output=tmp_path,
        protocol=ProtocolVersion.V1,
        trackers=["http://single.example/announce"],
    )
    _, metainfo, _ = create_torrent(spec)
    # BEP 19 also allows a single string for url-list in external metainfo dicts
    metainfo["url-list"] = "https://single-seed.example/file.dat"

    uri = build_magnet_uri(metainfo, parse_magnet_uri_spec("t5,ws5"))
    query = urllib.parse.parse_qs(uri.removeprefix("magnet:?"))
    assert query["tr"] == ["http://single.example/announce"]
    assert query["ws"] == ["https://single-seed.example/file.dat"]


@pytest.mark.parametrize("protocol", [ProtocolVersion.V1, ProtocolVersion.V2, ProtocolVersion.HYBRID])
def test_build_magnet_uri_multi_file_size(
    exclude_test_folder: Path,
    tmp_path: Path,
    protocol: ProtocolVersion,
) -> None:
    spec = TorrentSpec(
        target=exclude_test_folder,
        output=tmp_path,
        protocol=protocol,
        piece_length=16,
    )
    _, metainfo, total_size = create_torrent(spec)

    uri = build_magnet_uri(metainfo, parse_magnet_uri_spec("xl"))
    query = urllib.parse.parse_qs(uri.removeprefix("magnet:?"))
    assert query["xl"] == [str(total_size)]


@pytest.mark.parametrize(
    ("metainfo", "spec_str", "error_match"),
    [
        ({}, "", "missing a valid 'info' dictionary"),
        ({"info": "not-a-dict"}, "", "missing a valid 'info' dictionary"),
        ({"info": {"name": "broken"}}, "", "neither a valid v1 nor v2 torrent"),
        ({"info": {"name": "broken", "pieces": b"\x00" * 20}}, "xl", "Cannot determine payload size"),
    ],
)
def test_build_magnet_uri_invalid_metainfo_raises(
    metainfo: dict[str, Any],
    spec_str: str,
    error_match: str,
) -> None:
    with pytest.raises(ValueError, match=error_match):
        build_magnet_uri(metainfo, parse_magnet_uri_spec(spec_str))
