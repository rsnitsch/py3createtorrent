#!/usr/bin/env python3
"""
Copyright (C) 2010-2026 Robert Nitsch
Licensed according to LGPL v3.
"""

import hashlib
import re
import urllib.parse
from typing import Any

from bencodepy import bencode

from .models import MagnetField, MagnetSpecItem, MagnetUriSpec

_TRACKER_TOKEN_PATTERN = re.compile(r"^t(\d+)$", re.IGNORECASE)
_WEBSEED_TOKEN_PATTERN = re.compile(r"^ws(\d+)$", re.IGNORECASE)


def parse_magnet_uri_spec(raw: str) -> MagnetUriSpec:
    """
    Parse a comma-separated magnet URI specification string such as 'dn,t1,xl'.
    Preserves the given token order; 'xt' is always prepended implicitly.
    """
    stripped = raw.strip()
    if not stripped:
        return MagnetUriSpec()

    items: list[MagnetSpecItem] = []
    seen_fields: set[MagnetField] = set()

    for part in stripped.split(","):
        token = part.strip()
        if not token:
            raise ValueError(f"Invalid magnet specification '{raw}': empty token.")

        lowered = token.lower()
        if lowered == "xt":
            raise ValueError(
                f"Invalid magnet specification token '{token}': "
                "'xt' is always included implicitly at the start and must not be specified."
            )

        item: MagnetSpecItem | None = None
        if lowered == "dn":
            item = MagnetSpecItem(MagnetField.NAME)
        elif lowered == "xl":
            item = MagnetSpecItem(MagnetField.SIZE)
        elif tracker_match := _TRACKER_TOKEN_PATTERN.match(token):
            item = MagnetSpecItem(MagnetField.TRACKERS, limit=int(tracker_match.group(1)))
        elif webseed_match := _WEBSEED_TOKEN_PATTERN.match(token):
            item = MagnetSpecItem(MagnetField.WEBSEEDS, limit=int(webseed_match.group(1)))

        if item is None:
            raise ValueError(
                f"Invalid magnet specification token '{token}'. "
                "Supported tokens: 'dn', 'xl', 'tN' (trackers), 'wsN' (webseeds)."
            )

        if item.field in seen_fields:
            raise ValueError(f"Duplicate magnet specification token '{token}' in '{raw}'.")

        seen_fields.add(item.field)
        items.append(item)

    return MagnetUriSpec(tuple(items))


def _calculate_metainfo_size(info: dict[str, Any]) -> int:
    """
    Determine the total payload size in bytes directly from the 'info' dictionary,
    supporting v1 single-file, v1 multi-file (excluding BEP 47 pad files), and v2 file trees.
    """
    if "length" in info:
        return int(info["length"])

    if "file tree" in info:
        return _sum_file_tree(info["file tree"])

    if "files" in info:
        return sum(int(entry["length"]) for entry in info["files"] if entry.get("attr") != "p")

    raise ValueError("Cannot determine payload size from torrent 'info' dictionary.")


def _sum_file_tree(node: dict[str, Any]) -> int:
    total = 0
    for key, value in node.items():
        if key == "":
            total += int(value["length"])
        elif isinstance(value, dict):
            total += _sum_file_tree(value)
    return total


def _extract_trackers(metainfo: dict[str, Any]) -> list[str]:
    trackers: list[str] = []
    if "announce-list" in metainfo:
        for tier in metainfo["announce-list"]:
            for tracker in tier:
                if tracker not in trackers:
                    trackers.append(tracker)
    elif "announce" in metainfo:
        trackers.append(metainfo["announce"])
    return trackers


def build_magnet_uri(metainfo: dict[str, Any], spec: MagnetUriSpec) -> str:
    """
    Build a magnet URI (BEP 9 / BEP 52) from a torrent metainfo dictionary
    according to the given MagnetUriSpec.
    """
    info = metainfo.get("info")
    if not isinstance(info, dict):
        raise ValueError("Metainfo dictionary is missing a valid 'info' dictionary.")  # noqa: TRY004

    info_bencoded: bytes = bencode(info)  # type: ignore[no-untyped-call]
    has_v1 = "pieces" in info
    has_v2 = info.get("meta version") == 2

    if not has_v1 and not has_v2:
        raise ValueError("Metainfo 'info' dictionary is neither a valid v1 nor v2 torrent.")

    params: list[str] = []

    # 1. Exact Topic (xt) - always included first
    if has_v1:
        v1_hash = hashlib.sha1(info_bencoded, usedforsecurity=False).hexdigest()
        params.append(f"xt=urn:btih:{v1_hash}")
    if has_v2:
        v2_hash = hashlib.sha256(info_bencoded, usedforsecurity=False).hexdigest()
        # 1220 is the multihash prefix for SHA-256 (0x12) with 32-byte digest (0x20)
        params.append(f"xt=urn:btmh:1220{v2_hash}")

    # 2. Remaining parameters in the exact order defined by spec.items
    for item in spec.items:
        match item.field:
            case MagnetField.NAME:
                if "name" in info:
                    encoded_name = urllib.parse.quote(str(info["name"]), safe="")
                    params.append(f"dn={encoded_name}")
            case MagnetField.SIZE:
                total_size = _calculate_metainfo_size(info)
                params.append(f"xl={total_size}")
            case MagnetField.TRACKERS:
                limit = item.limit or 0
                if limit > 0:
                    for tracker in _extract_trackers(metainfo)[:limit]:
                        encoded_tracker = urllib.parse.quote(tracker, safe="")
                        params.append(f"tr={encoded_tracker}")
            case MagnetField.WEBSEEDS:
                limit = item.limit or 0
                if limit > 0 and "url-list" in metainfo:
                    raw_webseeds = metainfo["url-list"]
                    webseeds = [raw_webseeds] if isinstance(raw_webseeds, str) else list(raw_webseeds)
                    for webseed in webseeds[:limit]:
                        encoded_webseed = urllib.parse.quote(webseed, safe="")
                        params.append(f"ws={encoded_webseed}")

    return "magnet:?" + "&".join(params)
