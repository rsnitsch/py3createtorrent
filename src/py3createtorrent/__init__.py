#!/usr/bin/env python3
"""
Create torrents via command line — classic v1, modern v2 or hybrid (BEP 52).

Copyright (C) 2010-2026 Robert Nitsch
Licensed according to LGPL v3.
"""

from ._version import __version__
from .cli import main, parse_args, print_summary
from .filesystem import compile_exclude_rules, resolve_output_path, scan_target
from .hashing import calculate_piece_length, hash_files, is_power_of_two, merkle_root
from .magnet import build_magnet_uri, parse_magnet_uri_spec
from .models import (
    BLOCK_SIZE,
    DEFAULT_BEST_TRACKERS_URL,
    DEFAULT_MAGNET_SPEC,
    KIB,
    MIB,
    NAME_PATTERN,
    READ_CHUNK_SIZE,
    SOURCE_PATTERN,
    FileEntry,
    MagnetField,
    MagnetSpecItem,
    MagnetUriSpec,
    ProtocolVersion,
    TorrentSpec,
)
from .torrent import build_file_tree, create_torrent, parse_date, parse_nodes, resolve_trackers

__all__ = [
    "BLOCK_SIZE",
    "DEFAULT_BEST_TRACKERS_URL",
    "DEFAULT_MAGNET_SPEC",
    "KIB",
    "MIB",
    "NAME_PATTERN",
    "READ_CHUNK_SIZE",
    "SOURCE_PATTERN",
    "FileEntry",
    "MagnetField",
    "MagnetSpecItem",
    "MagnetUriSpec",
    "ProtocolVersion",
    "TorrentSpec",
    "__version__",
    "build_file_tree",
    "build_magnet_uri",
    "calculate_piece_length",
    "compile_exclude_rules",
    "create_torrent",
    "hash_files",
    "is_power_of_two",
    "main",
    "merkle_root",
    "parse_args",
    "parse_date",
    "parse_magnet_uri_spec",
    "parse_nodes",
    "print_summary",
    "resolve_output_path",
    "resolve_trackers",
    "scan_target",
]
