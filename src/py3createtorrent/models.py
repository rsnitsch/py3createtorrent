#!/usr/bin/env python3
"""
Copyright (C) 2010-2026 Robert Nitsch
Licensed according to LGPL v3.
"""

import datetime
import re
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

KIB = 2**10
MIB = KIB * KIB
BLOCK_SIZE = 16 * KIB  # BEP 52 fixed leaf block size (16 KiB)
READ_CHUNK_SIZE = 4 * MIB  # Cap single read buffer to 4 MiB (always a multiple of BLOCK_SIZE)
DEFAULT_BEST_TRACKERS_URL = "https://raw.githubusercontent.com/ngosang/trackerslist/master/trackers_best.txt"
DEFAULT_MAGNET_SPEC = "t1,dn,xl"
NAME_PATTERN = re.compile(r"^[A-Z0-9_\-., ()]+$", re.IGNORECASE)
SOURCE_PATTERN = re.compile(r"^[A-Z0-9_\-., ]+$", re.IGNORECASE)


class ProtocolVersion(StrEnum):
    V1 = "v1"
    V2 = "v2"
    HYBRID = "hybrid"


@dataclass(slots=True)
class FileEntry:
    abs_path: Path
    rel_parts: list[str]
    size: int
    v2_pieces_root: bytes | None = None
    v2_piece_layers: bytes | None = None


class MagnetField(StrEnum):
    NAME = "dn"
    SIZE = "xl"
    TRACKERS = "t"
    WEBSEEDS = "ws"


@dataclass(frozen=True, slots=True)
class MagnetSpecItem:
    field: MagnetField
    limit: int | None = None


@dataclass(frozen=True, slots=True)
class MagnetUriSpec:
    items: tuple[MagnetSpecItem, ...] = ()


@dataclass(slots=True)
class TorrentSpec:
    target: Path
    trackers: list[str] = field(default_factory=list[str])
    best_trackers_url: str = DEFAULT_BEST_TRACKERS_URL
    nodes: list[str] = field(default_factory=list[str])
    webseeds: list[str] = field(default_factory=list[str])
    exclude: list[Path] = field(default_factory=list[Path])
    exclude_pattern: list[str] = field(default_factory=list[str])
    exclude_pattern_ci: list[str] = field(default_factory=list[str])
    piece_length: int = 0
    private: bool = False
    protocol: ProtocolVersion = ProtocolVersion.HYBRID
    threads: int | None = None
    output: Path | None = None
    overwrite: bool = False
    name: str | None = None
    comment: str | None = None
    source: str | None = None
    date: datetime.datetime | None = None
    created_by: bool = True
