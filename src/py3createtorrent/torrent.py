#!/usr/bin/env python3
"""
Copyright (C) 2010-2026 Robert Nitsch
Licensed according to LGPL v3.
"""

import datetime
import logging
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from bencodepy import bencode

from ._version import __version__
from .filesystem import compile_exclude_rules, resolve_output_path, scan_target
from .hashing import calculate_piece_length, hash_files, is_power_of_two
from .models import KIB, NAME_PATTERN, SOURCE_PATTERN, FileEntry, ProtocolVersion, TorrentSpec

logger = logging.getLogger(__name__)


MAX_TRACKERS_RESPONSE_BYTES = 1 * 1024 * 1024  # 1 MiB


def _fetch_best_trackers(url: str, timeout: int = 15) -> list[str]:
    clean_url = url.strip()
    parsed = urllib.parse.urlparse(clean_url)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError(f"Best trackers URL must use HTTPS: '{clean_url}'")

    with urllib.request.urlopen(clean_url, timeout=timeout) as resp:  # noqa: S310
        raw = resp.read(MAX_TRACKERS_RESPONSE_BYTES + 1)
        if len(raw) > MAX_TRACKERS_RESPONSE_BYTES:
            raise ValueError("Best trackers response exceeds maximum allowed size.")
        return [line.strip() for line in raw.decode("utf-8").splitlines() if line.strip()]


def resolve_trackers(raw_trackers: list[str], best_trackers_url: str) -> list[str]:
    """
    Expand 'bestN' shortcuts and deduplicate tracker URLs while preserving order.
    """
    best_pattern = re.compile(r"^best(\d+)$", re.IGNORECASE)
    resolved: list[str] = []

    for tracker in raw_trackers:
        match = best_pattern.match(tracker.strip())
        if match:
            count = int(match.group(1))
            if count > 0:
                if not best_trackers_url.strip():
                    raise ValueError("Best trackers URL must not be empty.")
                logger.debug("Fetching top %d trackers from %s", count, best_trackers_url)
                lines = _fetch_best_trackers(best_trackers_url)
                resolved.extend(lines[:count])
        else:
            resolved.append(tracker.strip())

    # Deduplicate preserving order
    return list(dict.fromkeys(resolved))


def parse_date(value: int | str | None) -> int | None:
    """
    Parse a date specification into a UTC Unix timestamp, or None if disabled.
    Accepts 'now', 'disabled', non-negative Unix timestamps, or ISO 8601 strings.
    Legacy magic values -1 ('now') and -2 ('disabled') are accepted with a deprecation warning.
    """
    if value is None:
        return None

    # Deprecated legacy magic values from v1.x
    if value == -1 or (isinstance(value, str) and value.strip() == "-1"):
        logger.warning(
            "Passing '-1' to '-d' / '--date' is deprecated and will be removed in a future release. "
            "Use 'now' (or omit the option) instead."
        )
        return int(time.time())

    if value == -2 or (isinstance(value, str) and value.strip() == "-2"):
        logger.warning(
            "Passing '-2' to '-d' / '--date' is deprecated and will be removed in a future release. "
            "Use 'disabled' instead."
        )
        return None

    if isinstance(value, int):
        if value < 0:
            raise ValueError(f"Invalid date: Negative timestamp values are not allowed (got {value}).")
        return value

    normalized = value.strip().lower()
    if normalized == "now":
        return int(time.time())
    if normalized == "disabled":
        return None

    # Keep support for raw Unix timestamps for power users and scripts
    if normalized.isdigit():
        return int(normalized)

    try:
        # Python 3.11+ natively supports YYYY-MM-DD, YYYY-MM-DD HH:MM[:SS], 'T', 'Z', and offsets
        dt = datetime.datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(
            f"Invalid date '{value}'. Expected 'now', 'disabled', a Unix timestamp, "
            "or an ISO 8601 date (e.g. '2026-11-28 14:30')."
        ) from exc

    # Naive datetimes are interpreted in the local system timezone and converted to UTC
    timestamp = int(dt.timestamp())
    if timestamp < 0:
        raise ValueError(f"Invalid date '{value}': Dates before 1970-01-01 UTC are not supported.")
    return timestamp


def parse_nodes(raw_nodes: list[str], private: bool) -> list[list[str | int]]:
    """
    Validate and parse DHT bootstrap nodes given as 'host,port'.
    """
    if raw_nodes and private:
        raise ValueError(
            "DHT bootstrap nodes cannot be specified for a private torrent. Private torrents do not support DHT."
        )

    parsed: list[list[str | int]] = []
    for raw in raw_nodes:
        parts = raw.split(",")
        if len(parts) != 2 or not parts[0].strip():
            raise ValueError(f"Invalid format for DHT bootstrap node '{raw}'. Please use the format 'host,port'.")
        host = parts[0].strip()
        port_str = parts[1].strip()
        if not port_str.isdigit():
            raise ValueError(f"Invalid port number for DHT bootstrap node '{raw}'. Ports must be numeric.")
        port = int(port_str)
        if not (1 <= port <= 65535):
            raise ValueError(f"Port number out of range (1-65535) for DHT bootstrap node '{raw}'.")
        parsed.append([host, port])

    return parsed


def build_file_tree(entries: list[FileEntry], is_single_file: bool) -> dict[str, Any]:
    """
    Construct the BEP 52 'file tree' nested dictionary structure.
    """
    tree: dict[str, Any] = {}

    for entry in entries:
        # In single-file v2 torrents, the root key is still the file's name
        parts = entry.rel_parts
        current = tree
        for part in parts[:-1]:
            current = current.setdefault(part, {})

        leaf_meta: dict[str, Any] = {"length": entry.size}
        if entry.size > 0 and entry.v2_pieces_root is not None:
            leaf_meta["pieces root"] = entry.v2_pieces_root

        current[parts[-1]] = {"": leaf_meta}

    return tree


def create_torrent(spec: TorrentSpec) -> tuple[Path, dict[str, Any], int]:
    """
    Build the metainfo dictionary and write the .torrent file to disk.
    """
    parsed_nodes = parse_nodes(spec.nodes, spec.private)
    excluded_paths, excluded_patterns = compile_exclude_rules(
        target=spec.target,
        exclude=spec.exclude,
        exclude_pattern=spec.exclude_pattern,
        exclude_pattern_ci=spec.exclude_pattern_ci,
    )
    entries = scan_target(
        spec.target,
        excluded_paths=excluded_paths,
        excluded_patterns=excluded_patterns,
    )
    total_size = sum(e.size for e in entries)

    if total_size == 0:
        raise ValueError("Cannot create torrent for 0-byte data. Check your files and exclusions!")

    if spec.piece_length == 0:
        piece_length = calculate_piece_length(total_size)
        logger.debug("Calculated piece length: %d KiB", piece_length // KIB)
    else:
        piece_length = spec.piece_length * KIB
        if piece_length < 16 * KIB or not is_power_of_two(piece_length):
            raise ValueError("Piece length must be a power of two and at least 16 KiB.")

    trackers = resolve_trackers(spec.trackers, spec.best_trackers_url)
    webseeds = list(dict.fromkeys(w.strip() for w in spec.webseeds if w.strip()))
    is_single_file = spec.target.is_file()
    include_v1 = spec.protocol in (ProtocolVersion.V1, ProtocolVersion.HYBRID)
    include_v2 = spec.protocol in (ProtocolVersion.V2, ProtocolVersion.HYBRID)

    if spec.name is not None:
        torrent_name = spec.name.strip()
        if not torrent_name or not NAME_PATTERN.match(torrent_name):
            raise ValueError(
                f"Invalid name: '{spec.name}'. Allowed chars: A-Z, a-z, 0-9, any of {{.,_-()}} plus spaces."
            )
        if is_single_file:
            entries[0].rel_parts = [torrent_name]
    else:
        torrent_name = spec.target.resolve().name

    info: dict[str, Any] = {
        "name": torrent_name,
        "piece length": piece_length,
    }

    if spec.private:
        info["private"] = 1

    if spec.source is not None:
        source = spec.source.strip()
        if not source or not SOURCE_PATTERN.match(source):
            raise ValueError(
                f"Invalid source: '{spec.source}'. Allowed chars: A-Z, a-z, 0-9, any of {{.,_-}} plus spaces."
            )
        info["source"] = source

    if spec.threads is not None and spec.threads < 1:
        raise ValueError(f"Thread count must be at least 1 (got {spec.threads}).")

    output_path = resolve_output_path(spec.output, info["name"])
    if not spec.overwrite and output_path.exists():
        raise FileExistsError(f"Output file already exists: '{output_path}' (use --overwrite to replace it).")

    # 1. Hash the files for v1 and/or v2
    v1_pieces, v1_files, piece_layers = hash_files(
        entries=entries,
        piece_length=piece_length,
        is_single_file=is_single_file,
        include_v1=include_v1,
        include_v2=include_v2,
        align_to_piece_boundaries=(spec.protocol == ProtocolVersion.HYBRID),
        max_workers=spec.threads,
    )

    if include_v2:
        info["meta version"] = 2
        info["file tree"] = build_file_tree(entries, is_single_file)

    if include_v1:
        assert v1_pieces is not None  # noqa: S101
        info["pieces"] = v1_pieces
        if is_single_file:
            info["length"] = total_size
        else:
            info["files"] = v1_files

    # 2. Outer metainfo dictionary
    metainfo: dict[str, Any] = {
        "info": info,
    }

    if spec.created_by:
        metainfo["created by"] = f"py3createtorrent v{__version__}"

    creation_date = parse_date(spec.date)
    if creation_date is not None:
        metainfo["creation date"] = creation_date

    if spec.comment:
        metainfo["comment"] = spec.comment

    if include_v2:
        metainfo["piece layers"] = piece_layers

    if trackers:
        metainfo["announce"] = trackers[0]
        if len(trackers) > 1:
            metainfo["announce-list"] = [[t] for t in trackers]

    if parsed_nodes:
        metainfo["nodes"] = parsed_nodes

    if webseeds:
        metainfo["url-list"] = webseeds

    logger.debug("Writing torrent file to: %s", output_path)
    mode = "wb" if spec.overwrite else "xb"
    with output_path.open(mode) as fh:
        fh.write(bencode(metainfo))

    return output_path, metainfo, total_size
